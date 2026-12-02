"""Draft reminder messages on a schedule (they still wait for staff approval; nothing is sent).

Usage (from project root):
    python -m scripts.draft_reminders            # uses REMINDER_DAYS_AHEAD from .env (default 7)
    python -m scripts.draft_reminders 3          # only dates in the next 3 days

Schedule it once a day, for example:
    Windows Task Scheduler:  .venv\\Scripts\\python.exe -m scripts.draft_reminders   (start in: project folder)
    Linux cron (Docker):     0 8 * * *  docker compose exec -T api python -m scripts.draft_reminders
"""
import sys

from sqlalchemy import text

from app.config import get_settings
from app.db.session import SessionLocal
from app.reminders import draft_reminders


def main() -> int:
    days = int(sys.argv[1]) if len(sys.argv) > 1 else get_settings().reminder_days_ahead
    if not 0 <= days <= 30:
        print("days must be between 0 and 30")
        return 1
    with SessionLocal() as db:
        result = draft_reminders(db, days)
        db.execute(
            text("INSERT INTO audit_log (action, entity) VALUES (:a, 'message')"),
            {"a": f"draft_reminders:scheduled:{result['created']}"},
        )
        db.commit()
    print(f"Drafted {result['created']} reminder(s) for staff approval "
          f"(skipped: {result['skipped_recent']} already drafted recently, "
          f"{result['skipped_no_contact']} with no contact details).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
