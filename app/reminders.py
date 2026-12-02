"""Reminder DRAFTS ("3 documents still missing", "your counselling date is Friday").

Fixed templates, no AI. Every reminder is saved as a PENDING message and waits for staff
approval like any other message; nothing here sends anything. Run from the Messages page or
on a schedule with `python -m scripts.draft_reminders`.
"""
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.verification.rules import load_checklist, missing_documents
from app.whatsapp import normalize_phone, whatsapp_configured

STEP_LABELS = {
    "documents": "document submission",
    "review": "document verification",
    "counselling": "counselling",
    "fee": "fee payment",
}
REPEAT_AFTER_DAYS = 7  # the same "missing documents" reminder is not drafted again within a week


@dataclass(frozen=True)
class Draft:
    applicant_id: int
    key: str
    body: str


def friendly_date(d: date, today: date) -> str:
    """'Friday, 12 December 2026', with 'today' / 'tomorrow' when it applies."""
    base = f"{d:%A}, {d.day} {d:%B %Y}"
    if d == today:
        return "today, " + base
    if d == today + timedelta(days=1):
        return "tomorrow, " + base
    return base


def missing_docs_message(name: str, labels: list[str]) -> str:
    n = len(labels)
    what = "1 document is" if n == 1 else f"{n} documents are"
    items = "\n".join(f"- {x}" for x in labels)
    return (
        f"Dear {name},\n\n"
        f"{what} still missing from your VIIT admission application:\n{items}\n\n"
        "Please upload them under 'My application' in your VIIT Admissions account, "
        "or bring them to the admissions office.\n\n"
        "Regards,\nAdmissions Office"
    )


def step_date_message(name: str, step: str, when: date, today: date, note: str | None) -> str:
    extra = f"\n\nDetails: {note}" if note else ""
    return (
        f"Dear {name},\n\n"
        f"This is a reminder that your {STEP_LABELS.get(step, step)} is on {friendly_date(when, today)}."
        f"{extra}\n\n"
        "Please contact the admissions office if you cannot make it.\n\n"
        "Regards,\nAdmissions Office"
    )


def build_drafts(applicants: list[dict], steps: list[dict], checklist: dict, today: date,
                 days_ahead: int) -> list[Draft]:
    """applicants: {id, full_name, doc_types}; steps: {applicant_id, step, status, scheduled_date, note}."""
    labels = checklist.get("labels", {})
    names = {a["id"]: a["full_name"] for a in applicants}
    out: list[Draft] = []
    for a in applicants:
        missing = missing_documents(checklist["required_documents"], set(a["doc_types"]))
        if missing:
            out.append(Draft(a["id"], "missing:" + ",".join(missing),
                             missing_docs_message(a["full_name"], [labels.get(m, m) for m in missing])))
    for s in steps:
        d = s["scheduled_date"]
        if s["status"] == "done" or d is None or s["applicant_id"] not in names:
            continue
        if today <= d <= today + timedelta(days=days_ahead):
            out.append(Draft(s["applicant_id"], f"step:{s['step']}:{d.isoformat()}",
                             step_date_message(names[s["applicant_id"]], s["step"], d, today, s.get("note"))))
    return out


def draft_reminders(db: Session, days_ahead: int, today: date | None = None) -> dict:
    """Create pending reminder messages. Returns counts. Caller commits."""
    today = today or date.today()
    checklist = load_checklist()
    rows = db.execute(text(
        "SELECT a.id, a.full_name, COALESCE(array_agg(d.doc_type) FILTER (WHERE d.id IS NOT NULL), '{}') "
        "FROM applicants a LEFT JOIN documents d ON d.applicant_id = a.id GROUP BY a.id"
    )).all()
    applicants = [{"id": r[0], "full_name": r[1], "doc_types": list(r[2])} for r in rows]
    steps = [dict(r) for r in db.execute(text(
        "SELECT applicant_id, step, status, scheduled_date, note FROM applicant_steps "
        "WHERE scheduled_date IS NOT NULL"
    )).mappings().all()]
    contacts = {r[0]: r[1:] for r in db.execute(text(
        "SELECT a.id, COALESCE(e.email, su.email), COALESCE(e.phone, su.phone), su.id "
        "FROM applicants a LEFT JOIN enquiries e ON e.id = a.enquiry_id "
        "LEFT JOIN student_users su ON su.id = COALESCE(a.student_id, e.student_id)"
    )).all()}
    use_whatsapp = whatsapp_configured()

    created = skipped_recent = skipped_no_contact = 0
    for d in build_drafts(applicants, steps, checklist, today, days_ahead):
        key = f"{d.applicant_id}:{d.key}"
        window = "now() - make_interval(days => :w)" if d.key.startswith("missing:") else "'-infinity'"
        exists = db.execute(
            text(f"SELECT 1 FROM outbound_messages WHERE reminder_key = :k AND created_at > {window} LIMIT 1"),
            {"k": key, "w": REPEAT_AFTER_DAYS},
        ).first()
        if exists:
            skipped_recent += 1
            continue
        email, phone, student_id = contacts.get(d.applicant_id, (None, None, None))
        if not (email or phone or student_id):
            skipped_no_contact += 1
            continue
        channel = "whatsapp" if use_whatsapp and normalize_phone(phone) else "email"
        db.execute(
            text("INSERT INTO outbound_messages (applicant_id, channel, body, kind, reminder_key) "
                 "VALUES (:a, :c, :b, 'reminder', :k)"),
            {"a": d.applicant_id, "c": channel, "b": d.body, "k": key},
        )
        created += 1
    return {"created": created, "skipped_recent": skipped_recent, "skipped_no_contact": skipped_no_contact}
