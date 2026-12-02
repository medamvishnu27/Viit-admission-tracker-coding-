import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.assignment import auto_assign
from app.chatbot.graph import build_graph, handoff_message
from app.chatbot.language import detect_language
from app.chatbot.llm import generate_answer, translate_to_english
from app.chatbot.retrieval import retrieve
from app.auth import Student, get_current_student, get_optional_student
from app.chatbot.schemas import ChatRequest, ChatResponse, ContactRequest, FeedbackRequest
from app.config import get_settings
from app.db.session import get_db
from app.ratelimit import limiter

log = logging.getLogger("viit.chat")
router = APIRouter(tags=["chat"])
settings = get_settings()


def _get_or_create_enquiry(db: Session, req: ChatRequest, student: Student | None = None) -> int:
    row = db.execute(
        text("SELECT id FROM enquiries WHERE session_id = :s ORDER BY id LIMIT 1"),
        {"s": req.session_id},
    ).first()
    if row:
        # fill in contact details if the user shared them later
        db.execute(
            text(
                "UPDATE enquiries SET "
                "name = COALESCE(:name, name), phone = COALESCE(:phone, phone), "
                "email = COALESCE(:email, email), region = COALESCE(:region, region), "
                "course_interest = COALESCE(:course, course_interest), "
                "student_id = COALESCE(student_id, :sid) WHERE id = :id"
            ),
            {
                "name": req.name, "phone": req.phone, "email": req.email,
                "region": req.region, "course": req.course_interest, "id": row[0],
                "sid": student.id if student else None,
            },
        )
        return row[0]
    return db.execute(
        text(
            "INSERT INTO enquiries (session_id, name, phone, email, course_interest, source, region, "
            "student_id) VALUES (:s, :name, :phone, :email, :course, :source, :region, :sid) "
            "RETURNING id"
        ),
        {
            "s": req.session_id, "name": req.name or (student.full_name if student else None),
            "phone": req.phone, "email": req.email or (student.email if student else None),
            "course": req.course_interest, "source": req.source, "region": req.region,
            "sid": student.id if student else None,
        },
    ).scalar_one()


@router.post("/chat", response_model=ChatResponse)
@limiter.limit(settings.chat_rate_limit)
def chat(
    request: Request,
    body: ChatRequest,
    db: Session = Depends(get_db),
    student: Student | None = Depends(get_optional_student),
):
    enquiry_id = _get_or_create_enquiry(db, body, student)
    db.commit()  # keep the enquiry even if the AI step fails and we have to roll back

    history_rows = db.execute(
        text(
            "SELECT role, message FROM conversations WHERE session_id = :s "
            "ORDER BY id DESC LIMIT 6"
        ),
        {"s": body.session_id},
    ).all()
    history = [(r[0], r[1]) for r in reversed(history_rows)]

    # The typed text decides; the language button is only a hint for very short messages.
    lang = detect_language(body.message)
    if lang == "en" and body.lang == "te" and len(body.message.split()) <= 3:
        lang = "te"

    graph = build_graph(
        retrieve_fn=lambda q: retrieve(db, q),
        generate_fn=generate_answer,
        min_score=settings.retrieval_min_score,
        translate_fn=translate_to_english,
    )
    try:
        state = graph.invoke({"message": body.message, "history": history, "lang": lang})
    except Exception:
        # Model/API outage: never invent an answer. Hand the user to a counsellor and log it.
        log.exception("chat graph failed")
        db.rollback()
        state = {
            "answer": handoff_message(lang), "handed_off": True,
            "reason": "assistant_error", "hits": [], "confidence": None,
        }

    answer = state["answer"]
    handed_off = bool(state.get("handed_off"))
    confidence = state.get("confidence")
    lang = state.get("lang", lang)

    db.execute(
        text(
            "INSERT INTO conversations (enquiry_id, session_id, role, message, lang) "
            "VALUES (:e, :s, 'user', :m, :l)"
        ),
        {"e": enquiry_id, "s": body.session_id, "m": body.message, "l": lang},
    )
    answer_id = db.execute(
        text(
            "INSERT INTO conversations (enquiry_id, session_id, role, message, confidence, handed_off, lang) "
            "VALUES (:e, :s, 'assistant', :m, :c, :h, :l) RETURNING id"
        ),
        {"e": enquiry_id, "s": body.session_id, "m": answer, "c": confidence, "h": handed_off, "l": lang},
    ).scalar_one()
    if handed_off:
        handoff_id = db.execute(
            text(
                "INSERT INTO handoffs (session_id, enquiry_id, reason, last_question) "
                "VALUES (:s, :e, :r, :q) RETURNING id"
            ),
            {
                "s": body.session_id, "e": enquiry_id,
                "r": state.get("reason", "unknown"), "q": body.message,
            },
        ).scalar_one()
        course = db.execute(
            text("SELECT COALESCE(NULLIF(trim(e.course_interest), ''), "
                 "(SELECT a.course FROM applicants a WHERE a.student_id = e.student_id)) "
                 "FROM enquiries e WHERE e.id = :e"), {"e": enquiry_id}
        ).scalar()
        auto_assign(db, handoff_id, course)
        log.info("handoff session=%s reason=%s", body.session_id, state.get("reason"))
    db.commit()

    sources = sorted({h.source for h in state.get("hits", [])}) if not handed_off else []
    return ChatResponse(
        answer=answer, handed_off=handed_off, confidence=confidence, sources=sources,
        message_id=answer_id, lang=lang,
    )


@router.post("/chat/feedback")
@limiter.limit("30/minute")
def chat_feedback(request: Request, body: FeedbackRequest, db: Session = Depends(get_db)):
    """Thumbs up / down on an answer. Only the chat session that got the answer can rate it."""
    row = db.execute(
        text("SELECT id FROM conversations WHERE id = :i AND session_id = :s AND role = 'assistant'"),
        {"i": body.message_id, "s": body.session_id},
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Answer not found")
    db.execute(
        text(
            "INSERT INTO chat_feedback (conversation_id, rating, comment) VALUES (:c, :r, :t) "
            "ON CONFLICT (conversation_id) DO UPDATE SET rating = EXCLUDED.rating, "
            "comment = COALESCE(EXCLUDED.comment, chat_feedback.comment), created_at = now()"
        ),
        {"c": body.message_id, "r": body.rating, "t": (body.comment or "").strip() or None},
    )
    db.commit()
    return {"ok": True}


@router.post("/chat/contact")
@limiter.limit("10/minute")
def chat_contact(request: Request, body: ContactRequest, db: Session = Depends(get_db)):
    """Visitor leaves a phone/email so a counsellor can reach them. Updates the enquiry only."""
    course = (body.course_interest or "").strip() or None
    res = db.execute(
        text(
            "UPDATE enquiries SET name = COALESCE(:n, name), phone = COALESCE(:p, phone), "
            "email = COALESCE(:e, email), course_interest = COALESCE(:c, course_interest) WHERE session_id = :s"
        ),
        {"n": body.name, "p": body.phone, "e": body.email, "c": course, "s": body.session_id},
    )
    if res.rowcount == 0:
        raise HTTPException(status_code=404, detail="Start a chat first")
    if course:
        # Now that we know the course, pass unclaimed hand-offs of this chat to that course's counsellor.
        for (hid,) in db.execute(
            text("SELECT id FROM handoffs WHERE session_id = :s AND status = 'open' AND claimed_by IS NULL"),
            {"s": body.session_id},
        ).all():
            auto_assign(db, hid, course)
    db.commit()
    return {"ok": True}


@router.get("/student/history")
def student_history(student: Student = Depends(get_current_student), db: Session = Depends(get_db)):
    """A logged-in student's earlier chat messages (oldest first, last 100)."""
    rows = db.execute(
        text(
            "SELECT c.id, c.role, c.message, c.handed_off, c.created_at, f.rating FROM conversations c "
            "LEFT JOIN chat_feedback f ON f.conversation_id = c.id "
            "JOIN enquiries e ON e.id = c.enquiry_id WHERE e.student_id = :sid "
            "ORDER BY c.id DESC LIMIT 100"
        ),
        {"sid": student.id},
    ).mappings().all()
    return [dict(r) for r in reversed(rows)]
