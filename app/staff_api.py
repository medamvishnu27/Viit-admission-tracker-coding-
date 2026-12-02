"""Counsellor + admin APIs: hand-offs, outbound message approval (email, WhatsApp, in-app),
reminder drafts, enquiries. Every endpoint requires a staff login (counsellor or admin)."""
import logging
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.assignment import mark_responded
from app.config import get_settings
from app.notify import send_email, valid_email
from app.auth import Staff, get_current_staff
from app.db.session import get_db
from app.reminders import draft_reminders
from app.whatsapp import normalize_phone, send_whatsapp, whatsapp_configured

log = logging.getLogger("viit.staff")
router = APIRouter(tags=["staff"])

Source = Literal["website", "whatsapp", "walk_in", "call", "social", "school_visit", "other"]
EnquiryStatus = Literal["new", "in_progress", "applied", "admitted", "closed"]


def _audit(db: Session, staff: Staff, action: str, entity: str, entity_id: int | None) -> None:
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) VALUES (:s, :a, :e, :i)"),
        {"s": staff.id, "a": action, "e": entity, "i": entity_id},
    )


# ---------------------------------------------------------------- hand-offs

# A hand-off is "overdue" when nobody has drafted a reply or resolved it within the SLA.
_OVERDUE = ("(h.status <> 'resolved' AND h.responded_at IS NULL "
            "AND h.created_at < now() - make_interval(hours => :sla))")


@router.get("/handoffs")
def list_handoffs(
    status: Literal["open", "claimed", "resolved", "overdue", "all"] = "open",
    mine: bool = False,
    limit: int = 100,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            "SELECT h.id, h.session_id, h.reason, h.last_question, h.status, h.created_at, "
            "h.enquiry_id, e.name, e.phone, e.email, e.course_interest, c.email AS claimed_by_email, "
            "h.assigned_to, asg.email AS assigned_to_email, asg.full_name AS assigned_to_name, "
            "h.responded_at, " + _OVERDUE + " AS overdue, "
            "round(extract(epoch FROM now() - h.created_at) / 3600)::int AS age_hours "
            "FROM handoffs h LEFT JOIN enquiries e ON e.id = h.enquiry_id "
            "LEFT JOIN staff_users c ON c.id = h.claimed_by "
            "LEFT JOIN staff_users asg ON asg.id = h.assigned_to "
            "WHERE (:s = 'all' OR h.status = :s OR (:s = 'overdue' AND " + _OVERDUE + ")) "
            "AND (NOT :mine OR COALESCE(h.claimed_by, h.assigned_to) = :me) "
            "ORDER BY " + _OVERDUE + " DESC, h.id DESC LIMIT :n"
        ),
        {"s": status, "n": min(max(limit, 1), 300), "sla": get_settings().handoff_sla_hours,
         "mine": mine, "me": staff.id},
    ).mappings().all()
    return [dict(r) for r in rows]


class AssignIn(BaseModel):
    staff_id: int = Field(gt=0)


@router.post("/handoffs/{handoff_id}/assign")
def assign_handoff(
    handoff_id: int, body: AssignIn, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    """Pass a hand-off to a colleague (e.g. the counsellor for that course)."""
    target = db.execute(
        text("SELECT email FROM staff_users WHERE id = :i AND active"), {"i": body.staff_id}
    ).first()
    if not target:
        raise HTTPException(404, "No active staff member with that id")
    row = db.execute(
        text("UPDATE handoffs SET assigned_to = :t, assigned_at = now() "
             "WHERE id = :i AND status <> 'resolved' RETURNING id"),
        {"t": body.staff_id, "i": handoff_id},
    ).first()
    if not row:
        raise HTTPException(409, "Hand-off not found or already resolved")
    _audit(db, staff, "assign_handoff", "handoff", handoff_id)
    db.commit()
    return {"id": handoff_id, "assigned_to": body.staff_id, "assigned_to_email": target[0]}


@router.get("/staff-directory")
def staff_directory(staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)):
    """Active colleagues for the 'assign to' list (no passwords, no inactive accounts)."""
    rows = db.execute(
        text("SELECT id, full_name, email, role, courses FROM staff_users WHERE active ORDER BY full_name, id")
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/handoffs/{handoff_id}/conversation")
def handoff_conversation(
    handoff_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    h = db.execute(text("SELECT session_id FROM handoffs WHERE id = :i"), {"i": handoff_id}).first()
    if not h:
        raise HTTPException(404, "Hand-off not found")
    rows = db.execute(
        text("SELECT role, message, confidence, handed_off, created_at FROM conversations "
             "WHERE session_id = :s ORDER BY id LIMIT 200"),
        {"s": h[0]},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/handoffs/{handoff_id}/claim")
def claim_handoff(
    handoff_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    row = db.execute(
        text("UPDATE handoffs SET status = 'claimed', claimed_by = :s "
             "WHERE id = :i AND status = 'open' RETURNING id"),
        {"s": staff.id, "i": handoff_id},
    ).first()
    if not row:
        raise HTTPException(409, "Already claimed or resolved")
    _audit(db, staff, "claim_handoff", "handoff", handoff_id)
    db.commit()
    return {"id": handoff_id, "status": "claimed"}


@router.post("/handoffs/{handoff_id}/resolve")
def resolve_handoff(
    handoff_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    row = db.execute(
        text("UPDATE handoffs SET status = 'resolved', claimed_by = COALESCE(claimed_by, :s), "
             "responded_at = COALESCE(responded_at, now()) "
             "WHERE id = :i AND status IN ('open', 'claimed') RETURNING id"),
        {"s": staff.id, "i": handoff_id},
    ).first()
    if not row:
        raise HTTPException(409, "Already resolved or not found")
    _audit(db, staff, "resolve_handoff", "handoff", handoff_id)
    db.commit()
    return {"id": handoff_id, "status": "resolved"}


# ---------------------------------------------------------------- outbound messages

class MessageIn(BaseModel):
    applicant_id: int | None = None
    enquiry_id: int | None = None
    channel: Literal["email", "whatsapp", "sms"] = "email"
    body: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def has_target(self):
        if self.applicant_id is None and self.enquiry_id is None:
            raise ValueError("applicant_id or enquiry_id is required")
        return self


class MessageBody(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class MessageDecision(BaseModel):
    decision: Literal["approved", "rejected", "sent"]


@router.post("/messages", status_code=201)
def create_message(
    body: MessageIn, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    """Draft a message to a student/parent. It stays 'pending' until staff approve it."""
    new_id = db.execute(
        text("INSERT INTO outbound_messages (applicant_id, enquiry_id, channel, body) "
             "VALUES (:a, :e, :c, :b) RETURNING id"),
        {"a": body.applicant_id, "e": body.enquiry_id, "c": body.channel, "b": body.body.strip()},
    ).scalar_one()
    mark_responded(db, body.enquiry_id)  # a drafted reply stops the 24-hour hand-off clock
    _audit(db, staff, "draft_message", "message", new_id)
    db.commit()
    return {"id": new_id, "status": "pending"}


@router.get("/messages")
def list_messages(
    status: Literal["pending", "approved", "rejected", "sent"] = "pending",
    limit: int = 100,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            "SELECT m.id, m.channel, m.body, m.status, m.created_at, m.decided_at, "
            "COALESCE(a.full_name, e.name) AS recipient, e.phone, COALESCE(e.email, su.email) AS email, "
            "(su.id IS NOT NULL) AS has_account, m.email_status, m.in_app, m.send_error, m.sent_at, "
            "u.email AS decided_by_email, COALESCE(e.phone, su.phone) AS phone_any, m.wa_status, "
            "m.to_phone, m.kind "
            "FROM outbound_messages m LEFT JOIN applicants a ON a.id = m.applicant_id "
            "LEFT JOIN enquiries e ON e.id = COALESCE(m.enquiry_id, a.enquiry_id) "
            "LEFT JOIN student_users su ON su.id = COALESCE(a.student_id, e.student_id) "
            "LEFT JOIN staff_users u ON u.id = m.approved_by "
            "WHERE m.status = :s ORDER BY m.id DESC LIMIT :n"
        ),
        {"s": status, "n": min(max(limit, 1), 300)},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.put("/messages/{message_id}")
def edit_message(
    message_id: int,
    body: MessageBody,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text("UPDATE outbound_messages SET body = :b WHERE id = :i AND status = 'pending' RETURNING id"),
        {"b": body.body.strip(), "i": message_id},
    ).first()
    if not row:
        raise HTTPException(409, "Only pending messages can be edited")
    _audit(db, staff, "edit_message", "message", message_id)
    db.commit()
    return {"id": message_id}


@router.post("/messages/{message_id}/decision")
def decide_message(
    message_id: int,
    body: MessageDecision,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """pending -> approved | rejected, then approved -> sent (after staff send it by hand).
    Nothing is sent automatically by this system."""
    needed = "approved" if body.decision == "sent" else "pending"
    row = db.execute(
        text("UPDATE outbound_messages SET status = :d, approved_by = :s, decided_at = now() "
             "WHERE id = :i AND status = :need RETURNING id"),
        {"d": body.decision, "s": staff.id, "i": message_id, "need": needed},
    ).first()
    if not row:
        raise HTTPException(409, f"Message must be '{needed}' to mark it '{body.decision}'")
    _audit(db, staff, f"message:{body.decision}", "message", message_id)
    db.commit()
    return {"id": message_id, "status": body.decision}


@router.post("/messages/{message_id}/send")
def send_message(
    message_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    """Deliver an APPROVED message by its channel (email or WhatsApp) plus an in-app notification
    when the recipient has a student account. Pending or rejected messages can never be sent."""
    row = db.execute(
        text(
            "SELECT m.id, m.channel, m.body, m.status, COALESCE(e.email, su.email) AS to_email, "
            "su.id AS student_id, COALESCE(e.phone, su.phone) AS phone "
            "FROM outbound_messages m LEFT JOIN applicants a ON a.id = m.applicant_id "
            "LEFT JOIN enquiries e ON e.id = COALESCE(m.enquiry_id, a.enquiry_id) "
            "LEFT JOIN student_users su ON su.id = COALESCE(a.student_id, e.student_id) "
            "WHERE m.id = :i FOR UPDATE OF m"
        ),
        {"i": message_id},
    ).first()
    if not row:
        raise HTTPException(404, "Message not found")
    _, channel, body_text, status, to_email, student_id, phone = row
    if status != "approved":
        raise HTTPException(409, "Only approved messages can be sent")
    if channel == "sms":
        raise HTTPException(422, "SMS cannot be sent from here. Copy the text, send it by SMS, then mark it sent.")
    wa_number = normalize_phone(phone) if channel == "whatsapp" else None
    if channel == "whatsapp" and not whatsapp_configured():
        wa_number = None  # sending is switched off: only the in-app copy can go out
        if student_id is None:
            raise HTTPException(422, "WhatsApp sending is not set up on the server. Copy the text, send it from the office WhatsApp, then mark it sent.")
    can_external = valid_email(to_email) if channel == "email" else wa_number is not None
    if not can_external and student_id is None:
        missing = "email address" if channel == "email" else "usable mobile number"
        raise HTTPException(422, f"No {missing} and no student account for this recipient. Copy the text and mark it sent after you contact them.")

    in_app = False
    if student_id is not None:
        db.execute(
            text("INSERT INTO notifications (student_id, message_id, title, body) VALUES (:s, :m, :t, :b)"),
            {"s": student_id, "m": message_id, "t": "Message from VIIT Admissions", "b": body_text},
        )
        in_app = True

    ext_status, error, wa_id = ("no_address" if channel == "email" else "no_number"), None, None
    if can_external:
        try:
            if channel == "email":
                ext_status = send_email(to_email.strip(), body_text, reply_to=staff.email)
            else:
                ext_status, wa_id = send_whatsapp(wa_number, body_text)
        except Exception as exc:  # network, auth, refused recipient, template not approved...
            log.warning("%s for message %s failed: %s", channel, message_id, type(exc).__name__)
            ext_status, error = "failed", f"{type(exc).__name__}: {str(exc)[:150]}"

    delivered = in_app or ext_status in ("sent", "simulated")
    params = {"er": error, "i": message_id, "es": None, "t": None, "ws": None, "ph": None, "wid": wa_id}
    if channel == "email":
        params.update(es=ext_status, t=to_email if can_external else None)
    else:
        params.update(ws=ext_status, ph=wa_number)
    cols = ("email_status = COALESCE(:es, email_status), to_email = COALESCE(:t, to_email), "
            "wa_status = COALESCE(:ws, wa_status), to_phone = COALESCE(:ph, to_phone), "
            "wa_message_id = COALESCE(:wid, wa_message_id), send_error = :er")
    if delivered:
        db.execute(text(f"UPDATE outbound_messages SET status = 'sent', sent_at = now(), in_app = :ia, {cols} "
                        "WHERE id = :i"), {**params, "ia": in_app})
    else:
        db.execute(text(f"UPDATE outbound_messages SET {cols} WHERE id = :i"), params)
    _audit(db, staff, f"send_message:{'sent' if delivered else 'failed'}", "message", message_id)
    db.commit()
    if not delivered:
        what = "Email" if channel == "email" else "WhatsApp"
        why = f"{what} is not set up on the server" if ext_status == "not_configured" else (error or "unknown error")
        raise HTTPException(502, f"Could not send: {why}. The message is still approved; fix the problem and try again, or copy it and mark it sent.")
    if channel == "email":
        return {"id": message_id, "status": "sent", "email": ext_status, "in_app": in_app, "email_error": error}
    return {"id": message_id, "status": "sent", "whatsapp": ext_status, "in_app": in_app, "whatsapp_error": error}


@router.post("/reminders/draft", status_code=201)
def draft_reminder_messages(
    days_ahead: int | None = Query(default=None, ge=0, le=30),
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """Draft reminders (missing documents, upcoming dates). They wait on the Messages page for approval."""
    result = draft_reminders(db, days_ahead if days_ahead is not None else get_settings().reminder_days_ahead)
    _audit(db, staff, f"draft_reminders:{result['created']}", "message", None)
    db.commit()
    return result


# ---------------------------------------------------------------- enquiries

def _phone(v: str | None) -> str | None:
    if not v:
        return None
    if not re.fullmatch(r"\+?[0-9 \-]{7,20}", v):
        raise ValueError("invalid phone number")
    return v


def _email(v: str | None) -> str | None:
    if not v:
        return None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValueError("invalid email")
    return v


class EnquiryIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    course_interest: str | None = Field(default=None, max_length=80)
    source: Source = "walk_in"
    region: str | None = Field(default=None, max_length=80)
    status: EnquiryStatus = "new"

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v):
        return _phone(v)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v):
        return _email(v)


class EnquiryPatch(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    course_interest: str | None = Field(default=None, max_length=80)
    source: Source | None = None
    region: str | None = Field(default=None, max_length=80)
    status: EnquiryStatus | None = None

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v):
        return _phone(v)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v):
        return _email(v)


_ENQ_COLS = ("name", "phone", "email", "course_interest", "source", "region", "status")


@router.get("/enquiries")
def list_enquiries(
    status: EnquiryStatus | None = None,
    source: Source | None = None,
    q: str | None = Query(default=None, max_length=80),
    limit: int = 100,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            "SELECT id, name, phone, email, course_interest, source, region, status, "
            "student_id IS NOT NULL AS has_account, created_at FROM enquiries "
            "WHERE (CAST(:st AS text) IS NULL OR status = :st) "
            "AND (CAST(:so AS text) IS NULL OR source = :so) "
            "AND (CAST(:q AS text) IS NULL OR name ILIKE :ql OR phone ILIKE :ql OR email ILIKE :ql) "
            "ORDER BY id DESC LIMIT :n"
        ),
        {"st": status, "so": source, "q": q or None, "ql": f"%{q}%" if q else None,
         "n": min(max(limit, 1), 300)},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/enquiries", status_code=201)
def create_enquiry(
    body: EnquiryIn, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    """Record an enquiry that came in by phone, walk-in, school visit etc. (feeds analytics)."""
    new_id = db.execute(
        text(
            "INSERT INTO enquiries (session_id, name, phone, email, course_interest, source, "
            "region, status) VALUES (:sid, :n, :p, :e, :c, :so, :r, :st) RETURNING id"
        ),
        {"sid": f"manual-{uuid.uuid4().hex[:16]}", "n": body.name, "p": body.phone,
         "e": body.email, "c": body.course_interest, "so": body.source, "r": body.region,
         "st": body.status},
    ).scalar_one()
    _audit(db, staff, "create_enquiry", "enquiry", new_id)
    db.commit()
    return {"id": new_id}


@router.patch("/enquiries/{enquiry_id}")
def update_enquiry(
    enquiry_id: int,
    body: EnquiryPatch,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k in _ENQ_COLS}
    if not changes:
        raise HTTPException(422, "Nothing to update")
    # column names come from the fixed whitelist above, values are bound parameters
    sets = ", ".join(f"{col} = :{col}" for col in changes)
    row = db.execute(
        text(f"UPDATE enquiries SET {sets} WHERE id = :_id RETURNING id"),
        {**changes, "_id": enquiry_id},
    ).first()
    if not row:
        raise HTTPException(404, "Enquiry not found")
    _audit(db, staff, "update_enquiry", "enquiry", enquiry_id)
    db.commit()
    return {"id": enquiry_id, **changes}
