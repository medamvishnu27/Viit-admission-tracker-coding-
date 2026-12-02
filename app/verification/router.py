"""Staff-only document verification API. Every endpoint requires a staff login."""
import hashlib
import io
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import Staff, get_current_staff
from app.db.session import get_db
from app.ratelimit import limiter
from app.storage import FileMissing, StorageError, read_file, save_file
from app.verification.extract import ExtractionFailed, extract_fields
from app.verification.templates import doc_request_message
from app.verification.rules import (
    STAFF_COMPARE_CODES,
    Flag,
    allowed_doc_types,
    check_against_staff_values,
    load_checklist,
    missing_documents,
    run_document_checks,
)

log = logging.getLogger("viit.verification")
router = APIRouter(tags=["verification"])

MAX_BYTES = 5 * 1024 * 1024       # photos and scans
MAX_PDF_BYTES = 10 * 1024 * 1024  # multi-page PDFs
MAX_PDF_PAGES = 10
_EXT = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}


def detect_mime(data: bytes) -> str | None:
    """Trust the file's bytes, not the filename or the browser's claim."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def serve_file(stored: str) -> Response:
    """Send a stored document (local or Supabase) after the caller checked permissions."""
    try:
        data, mime = read_file(stored)
    except FileMissing:
        raise HTTPException(404, "The file is not stored on this server (it was probably uploaded on another machine, or the server has no permanent disk). Please upload it again.")
    except StorageError as e:
        log.error("could not read stored file: %s", e)
        raise HTTPException(503, "Could not load the file right now. Please try again in a minute.")
    return Response(content=data, media_type=mime, headers={"Cache-Control": "private, no-store"})


class PdfRejected(ValueError):
    pass


def pdf_page_count(data: bytes) -> int | None:
    """Number of pages, or None if pypdf cannot parse it (the AI may still read it).
    Raises PdfRejected for password-protected PDFs, which nobody can read automatically."""
    try:
        from pypdf import PdfReader
    except ImportError:  # optional dependency missing: skip the page check
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfRejected("This PDF is password-protected. Please upload it without a password.")
        return len(reader.pages)
    except PdfRejected:
        raise
    except Exception:
        return None


def file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _staff_values(db: Session, applicant_id: int) -> dict:
    row = db.execute(
        text("SELECT staff_rank, staff_inter_marks, staff_ssc_marks FROM applicants WHERE id = :i"),
        {"i": applicant_id},
    ).mappings().first()
    return dict(row) if row else {}


class ApplicantIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    course: str | None = Field(default=None, max_length=80)
    student_email: str | None = Field(default=None, max_length=120)  # link to a student account


class StaffValuesIn(BaseModel):
    """Values copied by staff from official lists (allotment order, board results)."""
    staff_rank: int | None = Field(default=None, ge=1, le=10_000_000)
    staff_inter_marks: float | None = Field(default=None, ge=0, le=10_000)
    staff_ssc_marks: float | None = Field(default=None, ge=0, le=10_000)


class ReviewIn(BaseModel):
    decision: Literal["approved", "rejected", "doc_requested"]


def _audit(db: Session, staff: Staff, action: str, entity: str, entity_id: int) -> None:
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) VALUES (:s, :a, :e, :i)"),
        {"s": staff.id, "a": action, "e": entity, "i": entity_id},
    )


@router.post("/applicants", status_code=201)
def create_applicant(
    body: ApplicantIn, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    student_id = None
    if body.student_email and body.student_email.strip():
        student_id = db.execute(
            text("SELECT id FROM student_users WHERE lower(email) = lower(:e)"),
            {"e": body.student_email.strip()},
        ).scalar()
        if student_id is None:
            raise HTTPException(404, "No student account with that email")
        if db.execute(text("SELECT 1 FROM applicants WHERE student_id = :s"), {"s": student_id}).first():
            raise HTTPException(409, "That student already has an application")
    new_id = db.execute(
        text("INSERT INTO applicants (full_name, course, student_id) VALUES (:n, :c, :s) RETURNING id"),
        {"n": body.full_name.strip(), "c": body.course, "s": student_id},
    ).scalar_one()
    _audit(db, staff, "create_applicant", "applicant", new_id)
    db.commit()
    return {"id": new_id, "full_name": body.full_name.strip(), "course": body.course}


@router.get("/applicants")
def list_applicants(
    limit: int = 100, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    rows = db.execute(
        text("SELECT a.id, a.full_name, a.course, a.created_at, (a.student_id IS NOT NULL) AS has_account, "
             "(SELECT count(*) FROM documents d WHERE d.applicant_id = a.id) AS documents, "
             "(SELECT count(*) FROM documents d WHERE d.applicant_id = a.id AND d.uploaded_by = 'student') AS student_uploads "
             "FROM applicants a ORDER BY a.id DESC LIMIT :n"),
        {"n": min(max(limit, 1), 200)},
    ).mappings().all()
    return [dict(r) for r in rows]


def store_and_check(
    db: Session, applicant_id: int, applicant_name: str, doc_type: str,
    file: UploadFile, uploaded_by: str,
) -> dict:
    """Validate the file, save it, read it with the AI, run the Python rules, store flags.
    Shared by the staff upload and the student self-upload. Caller writes the audit line and commits."""
    checklist = load_checklist()
    if doc_type not in allowed_doc_types(checklist):
        raise HTTPException(422, f"doc_type must be one of {allowed_doc_types(checklist)}")

    data = file.file.read(MAX_PDF_BYTES + 1)
    mime = detect_mime(data)
    if not mime:
        raise HTTPException(415, "Only PDF, JPG or PNG files are accepted")
    limit = MAX_PDF_BYTES if mime == "application/pdf" else MAX_BYTES
    if len(data) > limit:
        raise HTTPException(413, f"File too large (max {limit // (1024 * 1024)} MB for this file type)")

    pages = None
    if mime == "application/pdf":
        try:
            pages = pdf_page_count(data)
        except PdfRejected as e:
            raise HTTPException(415, str(e))
        if pages is not None and pages > MAX_PDF_PAGES:
            raise HTTPException(413, f"PDF has {pages} pages (max {MAX_PDF_PAGES}). Upload only the certificate pages.")

    # Duplicate check: the exact same file again for this applicant is refused; the same file under
    # ANOTHER applicant is accepted but flagged for staff (never shown to the student).
    digest = file_sha256(data)
    same = db.execute(
        text("SELECT doc_type, created_at FROM documents WHERE applicant_id = :a AND sha256 = :h LIMIT 1"),
        {"a": applicant_id, "h": digest},
    ).first()
    if same:
        raise HTTPException(409, f"This exact file was already uploaded on {same[1]:%d %b %Y}. No need to upload it again.")
    other = db.execute(
        text("SELECT d.applicant_id FROM documents d WHERE d.sha256 = :h AND d.applicant_id <> :a "
             "ORDER BY d.id LIMIT 1"),
        {"a": applicant_id, "h": digest},
    ).scalar()

    try:
        stored = save_file(data, _EXT[mime])  # local folder or private Supabase bucket; random name
    except StorageError as e:
        log.error("could not store upload: %s", e)
        raise HTTPException(503, "Could not save the file right now. Please try again in a minute.")

    try:
        extracted = extract_fields(data, mime)
    except ExtractionFailed:
        extracted = None

    percentage = None
    if extracted is None:
        flags = [Flag(
            "EXTRACTION_FAILED", "error",
            "Could not read this document automatically. Please review it manually.",
        )]
    else:
        percentage, flags = run_document_checks(
            doc_type, extracted, applicant_name, checklist, staff_values=_staff_values(db, applicant_id))
    if other is not None:
        flags.append(Flag(
            "DUPLICATE_OTHER_APPLICANT", "error",
            f"The identical file was already uploaded for applicant #{other}. Check that this is the right person's document.",
        ))

    status = "flagged" if flags else ("extracted" if extracted else "uploaded")
    doc_id = db.execute(
        text(
            "INSERT INTO documents (applicant_id, doc_type, file_path, extracted, status, uploaded_by, "
            "sha256, page_count) VALUES (:a, :t, :p, CAST(:x AS jsonb), :s, :u, :h, :pc) RETURNING id"
        ),
        {
            "a": applicant_id, "t": doc_type, "p": stored,
            "x": json.dumps(extracted) if extracted else None, "s": status, "u": uploaded_by,
            "h": digest, "pc": pages,
        },
    ).scalar_one()
    for f in flags:
        db.execute(
            text(
                "INSERT INTO verification_flags (document_id, applicant_id, code, severity, detail) "
                "VALUES (:d, :a, :c, :s, :t)"
            ),
            {"d": doc_id, "a": applicant_id, "c": f.code, "s": f.severity, "t": f.detail},
        )
    log.info("document %s (%s) for applicant %s: %d flags", doc_id, uploaded_by, applicant_id, len(flags))
    return {
        "document_id": doc_id, "doc_type": doc_type, "status": status, "percentage": percentage,
        "extracted": extracted, "flags": [f.__dict__ for f in flags], "page_count": pages,
    }


@router.post("/applicants/{applicant_id}/documents", status_code=201)
@limiter.limit("30/minute")
def upload_document(
    request: Request,
    applicant_id: int,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    applicant = db.execute(
        text("SELECT id, full_name FROM applicants WHERE id = :i"), {"i": applicant_id}
    ).first()
    if not applicant:
        raise HTTPException(404, "Applicant not found")
    result = store_and_check(db, applicant_id, applicant[1], doc_type, file, "staff")
    _audit(db, staff, "upload_document", "document", result["document_id"])
    db.commit()
    return result


@router.get("/applicants/{applicant_id}/verification")
def applicant_verification(
    applicant_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    applicant = db.execute(
        text("SELECT id, full_name, course, staff_rank, staff_inter_marks, staff_ssc_marks "
             "FROM applicants WHERE id = :i"), {"i": applicant_id}
    ).mappings().first()
    if not applicant:
        raise HTTPException(404, "Applicant not found")
    docs = db.execute(
        text("SELECT id, doc_type, status, extracted, uploaded_by, created_at, page_count FROM documents "
             "WHERE applicant_id = :i ORDER BY id"),
        {"i": applicant_id},
    ).mappings().all()
    flags = db.execute(
        text("SELECT id, document_id, code, severity, detail, review_status "
             "FROM verification_flags WHERE applicant_id = :i ORDER BY id"),
        {"i": applicant_id},
    ).mappings().all()
    checklist = load_checklist()
    missing = missing_documents(checklist["required_documents"], {d["doc_type"] for d in docs})
    applicant = dict(applicant)
    for k in ("staff_inter_marks", "staff_ssc_marks"):
        if applicant[k] is not None:
            applicant[k] = float(applicant[k])
    return {
        "applicant": applicant,
        "documents": [dict(d) for d in docs],
        "flags": [dict(f) for f in flags],
        "missing_documents": [
            {"doc_type": m, "label": checklist.get("labels", {}).get(m, m)} for m in missing
        ],
    }


@router.put("/applicants/{applicant_id}/staff-values")
def set_staff_values(
    applicant_id: int,
    body: StaffValuesIn,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """Save the rank / marks staff copied from official lists, then re-compare them (in Python)
    with every document already read. Old pending comparison flags are replaced."""
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Nothing to update")
    sets = ", ".join(f"{k} = :{k}" for k in changes)  # keys come from the Pydantic model only
    row = db.execute(text(f"UPDATE applicants SET {sets} WHERE id = :_id RETURNING id"),
                     {**changes, "_id": applicant_id}).first()
    if not row:
        raise HTTPException(404, "Applicant not found")
    values = _staff_values(db, applicant_id)
    docs = db.execute(
        text("SELECT id, doc_type, extracted FROM documents WHERE applicant_id = :a "
             "AND extracted IS NOT NULL AND doc_type IN ('rank_card','inter_marks','ssc_marks')"),
        {"a": applicant_id},
    ).all()
    new_flags = []
    for doc_id, doc_type, extracted in docs:
        db.execute(
            text("DELETE FROM verification_flags WHERE document_id = :d AND review_status = 'pending' "
                 "AND code = ANY(:codes)"),
            {"d": doc_id, "codes": list(STAFF_COMPARE_CODES)},
        )
        for f in check_against_staff_values(doc_type, extracted, values):
            db.execute(
                text("INSERT INTO verification_flags (document_id, applicant_id, code, severity, detail) "
                     "VALUES (:d, :a, :c, :s, :t)"),
                {"d": doc_id, "a": applicant_id, "c": f.code, "s": f.severity, "t": f.detail},
            )
            db.execute(text("UPDATE documents SET status = 'flagged' WHERE id = :d"), {"d": doc_id})
            new_flags.append({**f.__dict__, "document_id": doc_id})
    _audit(db, staff, "set_staff_values", "applicant", applicant_id)
    db.commit()
    return {"id": applicant_id, "flags": new_flags}


@router.get("/flags")
def list_flags(
    review_status: Literal["pending", "approved", "rejected", "doc_requested"] = "pending",
    limit: int = 100,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            "SELECT f.id, f.code, f.severity, f.detail, f.review_status, f.document_id, "
            "f.applicant_id, a.full_name, d.doc_type "
            "FROM verification_flags f JOIN applicants a ON a.id = f.applicant_id "
            "LEFT JOIN documents d ON d.id = f.document_id "
            "WHERE f.review_status = :s "
            "ORDER BY (f.severity = 'error') DESC, f.id LIMIT :n"
        ),
        {"s": review_status, "n": min(max(limit, 1), 300)},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/flags/{flag_id}/review")
def review_flag(
    flag_id: int,
    body: ReviewIn,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """Staff decision on a flag. Nothing is sent or decided automatically.
    'doc_requested' also drafts a message to the applicant, which staff must approve before sending."""
    row = db.execute(
        text(
            "UPDATE verification_flags SET review_status = :d, reviewed_by = :s, reviewed_at = now() "
            "WHERE id = :i RETURNING id, applicant_id, document_id, detail"
        ),
        {"d": body.decision, "s": staff.id, "i": flag_id},
    ).first()
    if not row:
        raise HTTPException(404, "Flag not found")
    _audit(db, staff, f"review_flag:{body.decision}", "flag", flag_id)
    draft_id = None
    if body.decision == "doc_requested":
        info = db.execute(
            text("SELECT a.full_name, d.doc_type FROM applicants a "
                 "LEFT JOIN documents d ON d.id = :d WHERE a.id = :a"),
            {"d": row[2], "a": row[1]},
        ).first()
        labels = load_checklist().get("labels", {})
        label = labels.get(info[1], info[1] or "document") if info else "document"
        draft_id = db.execute(
            text("INSERT INTO outbound_messages (applicant_id, channel, body, kind) "
                 "VALUES (:a, 'email', :b, 'doc_request') RETURNING id"),
            {"a": row[1], "b": doc_request_message(info[0] if info else "Applicant", label, row[3])},
        ).scalar_one()
        _audit(db, staff, "draft_message", "message", draft_id)
    db.commit()
    return {"id": flag_id, "review_status": body.decision, "draft_message_id": draft_id}


@router.get("/checklist")
def checklist(staff: Staff = Depends(get_current_staff)):
    c = load_checklist()
    return {
        "required": c["required_documents"],
        "optional": c.get("optional_documents", []),
        "labels": c.get("labels", {}),
    }


@router.get("/documents/{document_id}/file")
def download_document(
    document_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    row = db.execute(
        text("SELECT file_path FROM documents WHERE id = :i"), {"i": document_id}
    ).first()
    if not row:
        raise HTTPException(404, "Document not found")
    return serve_file(row[0])
