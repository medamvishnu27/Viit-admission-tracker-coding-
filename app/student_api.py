"""Student self-service: my application, upload my documents, my notifications.
Every endpoint requires a student login and only ever touches that student's own records.
The AI only reads and flags; staff review every flag. Students never see AI findings,
only a simple status for each document."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import Student, get_current_student
from app.db.session import get_db
from app.ratelimit import limiter
from app.steps import current_step, load_steps
from app.verification.router import UPLOAD_DIR, store_and_check
from app.verification.rules import load_checklist, missing_documents

router = APIRouter(prefix="/me", tags=["student"])
MAX_DOCS = 20


class ApplicationIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)  # exactly as printed on the certificates
    course: str | None = Field(default=None, max_length=80)


def _audit(db: Session, student: Student, action: str, entity: str, entity_id: int) -> None:
    db.execute(
        text("INSERT INTO audit_log (student_id, action, entity, entity_id) VALUES (:s, :a, :e, :i)"),
        {"s": student.id, "a": action, "e": entity, "i": entity_id},
    )


def _my_applicant(db: Session, student: Student):
    return db.execute(
        text("SELECT id, full_name, course FROM applicants WHERE student_id = :s"), {"s": student.id}
    ).mappings().first()


def student_doc_status(flag_states: list[str]) -> str:
    """Plain wording for the student. Nothing here is an admission decision."""
    if "doc_requested" in flag_states:
        return "upload_again"
    if "rejected" in flag_states:
        return "needs_attention"
    if "pending" in flag_states:
        return "under_review"
    if flag_states:
        return "checked"  # every flag was reviewed by staff and marked fine
    return "received"


@router.post("/application", status_code=201)
def create_application(
    body: ApplicationIn, student: Student = Depends(get_current_student), db: Session = Depends(get_db)
):
    if _my_applicant(db, student):
        raise HTTPException(409, "You already have an application")
    new_id = db.execute(
        text("INSERT INTO applicants (full_name, course, student_id) VALUES (:n, :c, :s) RETURNING id"),
        {"n": body.full_name.strip(), "c": body.course, "s": student.id},
    ).scalar_one()
    _audit(db, student, "create_application", "applicant", new_id)
    db.commit()
    return {"id": new_id}


@router.get("/application")
def my_application(student: Student = Depends(get_current_student), db: Session = Depends(get_db)):
    app_row = _my_applicant(db, student)
    checklist = load_checklist()
    labels = checklist.get("labels", {})
    if not app_row:
        return {"applicant": None, "documents": [], "required": [], "missing": []}
    docs = db.execute(
        text("SELECT id, doc_type, uploaded_by, created_at FROM documents WHERE applicant_id = :a ORDER BY id DESC"),
        {"a": app_row["id"]},
    ).mappings().all()
    flags = db.execute(
        text("SELECT document_id, review_status FROM verification_flags WHERE applicant_id = :a"),
        {"a": app_row["id"]},
    ).all()
    by_doc: dict[int, list[str]] = {}
    for doc_id, rs in flags:
        by_doc.setdefault(doc_id, []).append(rs)
    uploaded = {d["doc_type"] for d in docs}
    missing = missing_documents(checklist["required_documents"], uploaded)
    steps = load_steps(db, app_row["id"])
    return {
        "applicant": dict(app_row),
        "steps": [{k: s[k] for k in ("step", "title", "status", "scheduled_date", "completed_date", "note")}
                  for s in steps],
        "current_step": current_step(steps),
        "documents": [
            {"id": d["id"], "doc_type": d["doc_type"], "label": labels.get(d["doc_type"], d["doc_type"]),
             "uploaded_by": d["uploaded_by"], "created_at": d["created_at"],
             "status": student_doc_status(by_doc.get(d["id"], []))}
            for d in docs
        ],
        "required": [{"doc_type": k, "label": labels.get(k, k), "uploaded": k in uploaded}
                     for k in checklist["required_documents"]],
        "optional": [{"doc_type": k, "label": labels.get(k, k), "uploaded": k in uploaded}
                     for k in checklist.get("optional_documents", [])],
        "missing": [{"doc_type": m, "label": labels.get(m, m)} for m in missing],
    }


@router.post("/application/documents", status_code=201)
@limiter.limit("10/minute")
def upload_my_document(
    request: Request,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
):
    app_row = _my_applicant(db, student)
    if not app_row:
        raise HTTPException(409, "Start your application first")
    count = db.execute(
        text("SELECT count(*) FROM documents WHERE applicant_id = :a"), {"a": app_row["id"]}
    ).scalar_one()
    if count >= MAX_DOCS:
        raise HTTPException(429, "Upload limit reached. Please contact the admissions office.")
    result = store_and_check(db, app_row["id"], app_row["full_name"], doc_type, file, "student")
    _audit(db, student, "student_upload_document", "document", result["document_id"])
    db.commit()
    flags = result["flags"]
    # The student only learns that the document arrived and that staff will review it.
    return {
        "document_id": result["document_id"],
        "doc_type": result["doc_type"],
        "status": "under_review" if flags else "received",
    }


@router.get("/application/documents/{document_id}/file")
def my_document_file(
    document_id: int, student: Student = Depends(get_current_student), db: Session = Depends(get_db)
):
    row = db.execute(
        text("SELECT d.file_path FROM documents d JOIN applicants a ON a.id = d.applicant_id "
             "WHERE d.id = :d AND a.student_id = :s"),
        {"d": document_id, "s": student.id},
    ).first()
    if not row:
        raise HTTPException(404, "Document not found")
    path = Path(row[0]).resolve()
    if UPLOAD_DIR.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(path)


# ---------------------------------------------------------------- notifications

@router.get("/notifications")
def my_notifications(
    limit: int = 50, student: Student = Depends(get_current_student), db: Session = Depends(get_db)
):
    rows = db.execute(
        text("SELECT id, title, body, read_at, created_at FROM notifications "
             "WHERE student_id = :s ORDER BY id DESC LIMIT :n"),
        {"s": student.id, "n": min(max(limit, 1), 100)},
    ).mappings().all()
    unread = db.execute(
        text("SELECT count(*) FROM notifications WHERE student_id = :s AND read_at IS NULL"),
        {"s": student.id},
    ).scalar_one()
    return {"unread": unread, "items": [dict(r) for r in rows]}


@router.get("/notifications/unread-count")
def unread_count(student: Student = Depends(get_current_student), db: Session = Depends(get_db)):
    n = db.execute(
        text("SELECT count(*) FROM notifications WHERE student_id = :s AND read_at IS NULL"),
        {"s": student.id},
    ).scalar_one()
    return {"unread": n}


@router.post("/notifications/read-all")
def read_all(student: Student = Depends(get_current_student), db: Session = Depends(get_db)):
    db.execute(
        text("UPDATE notifications SET read_at = now() WHERE student_id = :s AND read_at IS NULL"),
        {"s": student.id},
    )
    db.commit()
    return {"ok": True}


@router.post("/notifications/{notification_id}/read")
def read_one(
    notification_id: int, student: Student = Depends(get_current_student), db: Session = Depends(get_db)
):
    row = db.execute(
        text("UPDATE notifications SET read_at = COALESCE(read_at, now()) "
             "WHERE id = :i AND student_id = :s RETURNING id"),
        {"i": notification_id, "s": student.id},
    ).first()
    if not row:
        raise HTTPException(404, "Notification not found")
    db.commit()
    return {"id": notification_id}
