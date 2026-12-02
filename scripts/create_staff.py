"""Create or update a staff login.

Usage (from project root):
    python -m scripts.create_staff                     # uses ADMIN_EMAIL / ADMIN_PASSWORD from .env
    python -m scripts.create_staff email@x.com 'Password123!' counsellor
"""
import sys

from sqlalchemy import text

from app.auth import hash_password
from app.config import get_settings
from app.db.session import SessionLocal


def main() -> int:
    s = get_settings()
    args = sys.argv[1:]
    email = (args[0] if len(args) > 0 else s.admin_email).strip().lower()
    password = args[1] if len(args) > 1 else s.admin_password
    role = args[2] if len(args) > 2 else "admin"

    if role not in ("counsellor", "admin"):
        print("role must be 'counsellor' or 'admin'")
        return 1
    if "@" not in email:
        print("Set a valid email (ADMIN_EMAIL in .env or as first argument)")
        return 1
    if len(password) < 10 or password in ("change-me-now", "change-me"):
        print("Password must be at least 10 characters and not a placeholder")
        return 1

    with SessionLocal() as db:
        db.execute(
            text(
                "INSERT INTO staff_users (email, password_hash, role) VALUES (:e, :p, :r) "
                "ON CONFLICT (email) DO UPDATE SET password_hash = :p, role = :r"
            ),
            {"e": email, "p": hash_password(password), "r": role},
        )
        db.commit()
    print(f"Staff user ready: {email} ({role})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
