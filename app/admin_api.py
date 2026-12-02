"""Admin-only: staff accounts (with the courses each handles), FAQ/knowledge base upload,
staff-written FAQ entries, audit log."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import Staff, hash_password, require_admin
from app.chatbot.ingest import ingest_text
from app.db.session import get_db
from app.ratelimit import client_ip

router = APIRouter(prefix="/admin", tags=["admin"])

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
MAX_KB_BYTES = 1_000_000
STAFF_FAQ_SOURCE = "staff_faq_entries.md"  # all staff-written Q&A entries live in this one KB source


def _clean_courses(v: list[str] | None) -> list[str] | None:
    if v is None:
        return None
    out: list[str] = []
    for c in v:
        c = re.sub(r"[^A-Za-z0-9&+ .-]", "", c or "").strip()[:30]
        if c and c.upper() not in (x.upper() for x in out):
            out.append(c)
    return out[:20]


def _audit(db: Session, staff: Staff, action: str, entity: str, entity_id: int | None) -> None:
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) VALUES (:s, :a, :e, :i)"),
        {"s": staff.id, "a": action, "e": entity, "i": entity_id},
    )


# ---------------------------------------------------------------- users

class UserCreate(BaseModel):
    email: str = Field(max_length=120)
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=10, max_length=72)
    role: Literal["counsellor", "admin"] = "counsellor"
    courses: list[str] = Field(default_factory=list, max_length=20)  # e.g. ["CSE", "IT"]; empty = any

    @field_validator("courses")
    @classmethod
    def _courses(cls, v):
        return _clean_courses(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.fullmatch(v):
            raise ValueError("invalid email")
        return v


class UserPatch(BaseModel):
    active: bool | None = None
    role: Literal["counsellor", "admin"] | None = None
    password: str | None = Field(default=None, min_length=10, max_length=72)
    courses: list[str] | None = Field(default=None, max_length=20)

    @field_validator("courses")
    @classmethod
    def _courses(cls, v):
        return _clean_courses(v)


@router.get("/users")
def list_users(admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT u.id, u.email, u.full_name, u.role, u.active, u.created_at, u.courses, "
             "(SELECT count(*) FROM handoffs h WHERE h.status <> 'resolved' "
             " AND COALESCE(h.claimed_by, h.assigned_to) = u.id) AS open_handoffs "
             "FROM staff_users u ORDER BY u.id")
    ).mappings().all()
    students = db.execute(text("SELECT count(*) FROM student_users")).scalar_one()
    return {"staff": [dict(r) for r in rows], "student_accounts": students}


@router.post("/users", status_code=201)
def create_user(body: UserCreate, admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    new_id = db.execute(
        text("INSERT INTO staff_users (email, password_hash, full_name, role, courses) "
             "VALUES (:e, :p, :n, :r, :c) ON CONFLICT (email) DO NOTHING RETURNING id"),
        {"e": body.email, "p": hash_password(body.password), "n": body.full_name.strip(),
         "r": body.role, "c": body.courses},
    ).scalar()
    if new_id is None:
        db.rollback()
        raise HTTPException(409, "A staff account with this email already exists")
    _audit(db, admin, f"create_user:{body.role}", "staff_user", new_id)
    db.commit()
    return {"id": new_id, "email": body.email, "role": body.role}


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UserPatch,
    admin: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id and (body.active is False or (body.role and body.role != "admin")):
        raise HTTPException(409, "You cannot deactivate or demote your own account")
    changes: dict = {}
    if body.active is not None:
        changes["active"] = body.active
    if body.role is not None:
        changes["role"] = body.role
    if body.password is not None:
        changes["password_hash"] = hash_password(body.password)
    if body.courses is not None:
        changes["courses"] = body.courses
    if not changes:
        raise HTTPException(422, "Nothing to update")
    sets = ", ".join(f"{col} = :{col}" for col in changes)  # fixed column names only
    row = db.execute(
        text(f"UPDATE staff_users SET {sets} WHERE id = :_id RETURNING id"),
        {**changes, "_id": user_id},
    ).first()
    if not row:
        raise HTTPException(404, "User not found")
    _audit(db, admin, "update_user:" + ",".join(k for k in changes if k != "password_hash")
           + (",password" if "password_hash" in changes else ""), "staff_user", user_id)
    db.commit()
    return {"id": user_id}


# ---------------------------------------------------------------- audit

@router.get("/audit")
def audit_log(limit: int = 100, admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT a.id, a.created_at, COALESCE(u.email, 'student:' || st.email) AS staff_email, a.action, a.entity, a.entity_id "
             "FROM audit_log a LEFT JOIN staff_users u ON u.id = a.staff_id "
             "LEFT JOIN student_users st ON st.id = a.student_id "
             "ORDER BY a.id DESC LIMIT :n"),
        {"n": min(max(limit, 1), 500)},
    ).mappings().all()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- knowledge base

def safe_source_name(filename: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", (filename or "").split("/")[-1].split("\\")[-1]).strip()
    return name[:100]


@router.get("/kb")
def list_kb(admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT source, count(*) AS chunks, max(created_at) AS updated FROM kb_chunks "
             "GROUP BY source ORDER BY source")
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/kb", status_code=201)
def upload_kb(
    file: UploadFile = File(...),
    admin: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Upload a FAQ/fee document (.md or .txt). Replaces the chunks of a file with the same name."""
    name = safe_source_name(file.filename or "")
    if not name.lower().endswith((".md", ".txt")):
        raise HTTPException(415, "Only .md or .txt files are accepted")
    raw = file.file.read(MAX_KB_BYTES + 1)
    if len(raw) > MAX_KB_BYTES:
        raise HTTPException(413, "File too large (max 1 MB)")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(415, "File must be UTF-8 text")
    try:
        n = ingest_text(db, name, content)
    except Exception:
        db.rollback()
        raise HTTPException(503, "Could not process the file right now. Please try again.")
    if n == 0:
        raise HTTPException(422, "The file has no text")
    _audit(db, admin, "upload_kb", "kb", None)
    db.commit()
    return {"source": name, "chunks": n}


@router.delete("/kb/{source}")
def delete_kb(source: str, admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    res = db.execute(text("DELETE FROM kb_chunks WHERE source = :s"), {"s": source})
    if res.rowcount == 0:
        raise HTTPException(404, "Source not found")
    _audit(db, admin, "delete_kb", "kb", None)
    db.commit()
    return {"deleted": res.rowcount}


# ---------------------------------------------------------------- staff-written FAQ entries

class KbEntryIn(BaseModel):
    question: str = Field(min_length=5, max_length=300)
    answer: str = Field(min_length=5, max_length=2000)


def _rebuild_staff_faq(db: Session) -> int:
    """Re-ingest all entries as one knowledge-base source. Caller commits."""
    rows = db.execute(text("SELECT question, answer FROM kb_entries ORDER BY id")).all()
    if not rows:
        db.execute(text("DELETE FROM kb_chunks WHERE source = :s"), {"s": STAFF_FAQ_SOURCE})
        return 0
    content = "\n\n".join(f"# {q.strip()}\n\n{a.strip()}" for q, a in rows)
    return ingest_text(db, STAFF_FAQ_SOURCE, content)


@router.get("/kb/entries")
def list_kb_entries(admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT k.id, k.question, k.answer, k.created_at, u.email AS created_by_email "
             "FROM kb_entries k LEFT JOIN staff_users u ON u.id = k.created_by ORDER BY k.id DESC")
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/kb/entries", status_code=201)
def add_kb_entry(body: KbEntryIn, admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    """Add a question and its official answer (written by staff, not AI). The chatbot can use it at once."""
    new_id = db.execute(
        text("INSERT INTO kb_entries (question, answer, created_by) VALUES (:q, :a, :u) RETURNING id"),
        {"q": body.question.strip(), "a": body.answer.strip(), "u": admin.id},
    ).scalar_one()
    try:
        chunks = _rebuild_staff_faq(db)
    except Exception:
        db.rollback()
        raise HTTPException(503, "Could not update the knowledge base right now. Please try again.")
    _audit(db, admin, "add_kb_entry", "kb_entry", new_id)
    db.commit()
    return {"id": new_id, "source": STAFF_FAQ_SOURCE, "chunks": chunks}


@router.delete("/kb/entries/{entry_id}")
def delete_kb_entry(entry_id: int, admin: Staff = Depends(require_admin), db: Session = Depends(get_db)):
    if db.execute(text("DELETE FROM kb_entries WHERE id = :i"), {"i": entry_id}).rowcount == 0:
        raise HTTPException(404, "Entry not found")
    try:
        _rebuild_staff_faq(db)
    except Exception:
        db.rollback()
        raise HTTPException(503, "Could not update the knowledge base right now. Please try again.")
    _audit(db, admin, "delete_kb_entry", "kb_entry", entry_id)
    db.commit()
    return {"deleted": entry_id}


# ---------------------------------------------------------------- deployment check

@router.get("/request-info")
def request_info(request: Request, admin: Staff = Depends(require_admin)):
    """Shows which visitor IP the rate limiter uses, to check CLIENT_IP_HEADER after deploying.
    Open it from two different networks (e.g. office Wi-Fi and phone data): rate_limit_key must differ."""
    h = request.headers
    return {
        "rate_limit_key": client_ip(request),
        "socket_address": request.client.host if request.client else None,
        "true_client_ip": h.get("true-client-ip"),
        "cf_connecting_ip": h.get("cf-connecting-ip"),
        "x_forwarded_for": h.get("x-forwarded-for"),
    }
