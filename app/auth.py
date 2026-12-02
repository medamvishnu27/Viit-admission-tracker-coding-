"""Authentication for three roles: student (optional), counsellor and admin.

bcrypt passwords + JWT bearer tokens. The token carries the role, but every request is also
checked against the database, so deactivating a user takes effect immediately.
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.ratelimit import limiter

log = logging.getLogger("viit.auth")
ALGORITHM = "HS256"
DEFAULT_SECRET = "change-me"
STAFF_ROLES = ("counsellor", "admin")

router = APIRouter(prefix="/auth", tags=["auth"])
oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/login")
oauth2_student_optional = OAuth2PasswordBearer(tokenUrl="/auth/student/login", auto_error=False)

# Pre-computed hash so a login for an unknown email takes as long as a real one.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt())
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class Staff(BaseModel):
    id: int
    email: str
    role: str
    full_name: str | None = None


class Student(BaseModel):
    id: int
    email: str
    full_name: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str | None = None
    full_name: str | None = None


class StudentRegister(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.fullmatch(v):
            raise ValueError("invalid email")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        if not v:
            return None
        if not re.fullmatch(r"\+?[0-9 \-]{7,20}", v):
            raise ValueError("invalid phone number")
        return v


# ---------- passwords and tokens ----------

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], password_hash.encode())
    except ValueError:
        return False


def create_access_token(
    user_id: int, secret: str | None = None, minutes: int | None = None, role: str = "counsellor"
) -> str:
    s = get_settings()
    secret = secret or s.jwt_secret
    if secret == DEFAULT_SECRET:
        raise RuntimeError("JWT_SECRET is not set in .env")
    exp = datetime.now(timezone.utc) + timedelta(minutes=minutes or s.jwt_expire_minutes)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, secret, algorithm=ALGORITHM)


def decode_claims(token: str, secret: str | None = None) -> dict:
    return jwt.decode(token, secret or get_settings().jwt_secret, algorithms=[ALGORITHM])


def decode_token(token: str, secret: str | None = None) -> int:
    return int(decode_claims(token, secret)["sub"])


# ---------- dependencies ----------

def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401, detail="Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
    )


def get_current_staff(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> Staff:
    try:
        claims = decode_claims(token)
        staff_id = int(claims["sub"])
        if claims.get("role") not in STAFF_ROLES:
            raise ValueError("not a staff token")
    except (JWTError, KeyError, ValueError):
        raise _unauthorized()
    row = db.execute(
        text("SELECT id, email, role, full_name, active FROM staff_users WHERE id = :i"),
        {"i": staff_id},
    ).first()
    if not row or not row[4]:
        raise _unauthorized()
    return Staff(id=row[0], email=row[1], role=row[2], full_name=row[3])


def require_admin(staff: Staff = Depends(get_current_staff)) -> Staff:
    if staff.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return staff


def _student_from_token(token: str, db: Session) -> Student:
    claims = decode_claims(token)
    if claims.get("role") != "student":
        raise ValueError("not a student token")
    row = db.execute(
        text("SELECT id, email, full_name FROM student_users WHERE id = :i"),
        {"i": int(claims["sub"])},
    ).first()
    if not row:
        raise ValueError("unknown student")
    return Student(id=row[0], email=row[1], full_name=row[2])


def get_current_student(
    token: str = Depends(oauth2_student_optional), db: Session = Depends(get_db)
) -> Student:
    if not token:
        raise _unauthorized()
    try:
        return _student_from_token(token, db)
    except (JWTError, KeyError, ValueError):
        raise _unauthorized()


def get_optional_student(
    token: str | None = Depends(oauth2_student_optional), db: Session = Depends(get_db)
) -> Student | None:
    """The public chat works without login; a valid student token just links the chat to them."""
    if not token:
        return None
    try:
        return _student_from_token(token, db)
    except (JWTError, KeyError, ValueError):
        return None


# ---------- staff login (counsellor and admin portals) ----------

def _staff_login(
    form: OAuth2PasswordRequestForm, db: Session, portal: Literal["any", "counsellor", "admin"]
) -> Token:
    if get_settings().jwt_secret == DEFAULT_SECRET:
        raise HTTPException(status_code=500, detail="Server is not configured (JWT_SECRET).")
    row = db.execute(
        text(
            "SELECT id, password_hash, role, full_name, active FROM staff_users "
            "WHERE lower(email) = lower(:e)"
        ),
        {"e": form.username.strip()},
    ).first()
    stored = row[1].encode() if row else _DUMMY_HASH
    ok = bcrypt.checkpw(form.password.encode()[:72], stored)
    if not row or not ok or not row[4]:
        log.warning("failed staff login attempt")
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if portal != "any" and row[2] != portal:
        # Correct password, wrong door: say so, so people use the right login page.
        raise HTTPException(
            status_code=403,
            detail="This account is an admin account. Use the Admin login."
            if row[2] == "admin"
            else "This account is a counsellor account. Use the Counsellor login.",
        )
    db.execute(
        text("INSERT INTO audit_log (staff_id, action) VALUES (:i, 'login')"), {"i": row[0]}
    )
    db.commit()
    return Token(
        access_token=create_access_token(row[0], role=row[2]), role=row[2], full_name=row[3]
    )


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    return _staff_login(form, db, "any")


@router.post("/counsellor/login", response_model=Token)
@limiter.limit("5/minute")
def counsellor_login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    return _staff_login(form, db, "counsellor")


@router.post("/admin/login", response_model=Token)
@limiter.limit("5/minute")
def admin_login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    return _staff_login(form, db, "admin")


@router.get("/me", response_model=Staff)
def me(staff: Staff = Depends(get_current_staff)):
    return staff


# ---------- student accounts ----------

@router.post("/student/register", response_model=Token, status_code=201)
@limiter.limit("5/minute")
def student_register(request: Request, body: StudentRegister, db: Session = Depends(get_db)):
    if get_settings().jwt_secret == DEFAULT_SECRET:
        raise HTTPException(status_code=500, detail="Server is not configured (JWT_SECRET).")
    new_id = db.execute(
        text(
            "INSERT INTO student_users (email, password_hash, full_name, phone) "
            "VALUES (:e, :p, :n, :ph) ON CONFLICT (email) DO NOTHING RETURNING id"
        ),
        {"e": body.email, "p": hash_password(body.password),
         "n": body.full_name.strip(), "ph": body.phone},
    ).scalar()
    if new_id is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    db.commit()
    return Token(
        access_token=create_access_token(new_id, role="student"),
        role="student", full_name=body.full_name.strip(),
    )


@router.post("/student/login", response_model=Token)
@limiter.limit("10/minute")
def student_login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    if get_settings().jwt_secret == DEFAULT_SECRET:
        raise HTTPException(status_code=500, detail="Server is not configured (JWT_SECRET).")
    row = db.execute(
        text("SELECT id, password_hash, full_name FROM student_users WHERE lower(email) = lower(:e)"),
        {"e": form.username.strip()},
    ).first()
    stored = row[1].encode() if row else _DUMMY_HASH
    ok = bcrypt.checkpw(form.password.encode()[:72], stored)
    if not row or not ok:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return Token(
        access_token=create_access_token(row[0], role="student"), role="student", full_name=row[2]
    )


@router.get("/student/me", response_model=Student)
def student_me(student: Student = Depends(get_current_student)):
    return student
