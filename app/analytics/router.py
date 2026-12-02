import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analytics.outreach import OutreachUnavailable, compact_summary, draft_plan
from app.analytics.queries import (
    enquiries_csv,
    quality_week_items,
    quality_weekly,
    summary,
    summary_csv,
    unanswered_questions,
)
from app.auth import Staff, get_current_staff, require_admin
from app.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary")
def analytics_summary(
    days: int = 30, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    data = summary(db, days)
    data["unanswered"] = unanswered_questions(db, days)
    return data


@router.get("/unanswered")
def analytics_unanswered(
    days: int = 30, top: int = Query(default=15, ge=1, le=100),
    staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db),
):
    """Most common questions the FAQ could not answer: what to add to the knowledge base next."""
    return unanswered_questions(db, days, top)


@router.get("/export.csv")
def export_csv(
    kind: Literal["summary", "enquiries"] = "summary",
    days: int = 30,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """summary: aggregate numbers (any staff). enquiries: one row per enquiry with contact details
    (admin only, written to the audit log)."""
    if kind == "enquiries":
        if staff.role != "admin":
            raise HTTPException(403, "Admin access required")
        body = enquiries_csv(db, days)
        db.execute(
            text("INSERT INTO audit_log (staff_id, action, entity) VALUES (:s, 'export_enquiries_csv', 'enquiry')"),
            {"s": staff.id},
        )
        db.commit()
    else:
        data = summary(db, days)
        body = summary_csv(data, unanswered_questions(db, days))
    name = f"viit-{kind}-{date.today().isoformat()}-{min(max(days, 1), 365)}d.csv"
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/quality")
def chat_quality(
    weeks: int = Query(default=8, ge=1, le=52),
    week: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    """Weekly chat quality: low-confidence answers and thumbs, plus the questions of one week
    (default: the latest week) so staff can grow the knowledge base."""
    rows = quality_weekly(db, weeks)
    chosen = week or (rows[0]["week"] if rows else None)
    if chosen:
        try:
            date.fromisoformat(chosen)
        except ValueError:
            raise HTTPException(422, "week must be a date YYYY-MM-DD")
    return {"weeks": rows, "week": chosen, "items": quality_week_items(db, chosen) if chosen else []}


@router.post("/outreach-plans/generate", status_code=201)
def generate_plan(
    days: int = 30, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)
):
    data = summary(db, days)
    try:
        plan = draft_plan(data)
    except OutreachUnavailable:
        raise HTTPException(503, "The assistant is busy right now. Please try again in a minute.")
    new_id = db.execute(
        text("INSERT INTO outreach_plans (period, summary, plan) VALUES (:p, :s, :pl) RETURNING id"),
        {"p": f"Last {data['days']} days", "s": json.dumps(compact_summary(data), default=str),
         "pl": plan},
    ).scalar_one()
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) "
             "VALUES (:s, 'generate_outreach_plan', 'outreach_plan', :i)"),
        {"s": staff.id, "i": new_id},
    )
    db.commit()
    return {"id": new_id, "status": "draft", "plan": plan}


@router.get("/outreach-plans")
def list_plans(
    status: Literal["draft", "approved", "rejected", "all"] = "all",
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text("SELECT p.id, p.period, p.plan, p.status, p.created_at, u.email AS approved_by_email "
             "FROM outreach_plans p LEFT JOIN staff_users u ON u.id = p.approved_by "
             "WHERE (:s = 'all' OR p.status = :s) ORDER BY p.id DESC LIMIT 50"),
        {"s": status},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.post("/outreach-plans/{plan_id}/decision")
def decide_plan(
    plan_id: int,
    decision: Literal["approved", "rejected"],
    admin: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Only an admin approves an outreach plan."""
    row = db.execute(
        text("UPDATE outreach_plans SET status = :d, approved_by = :s "
             "WHERE id = :i AND status = 'draft' RETURNING id"),
        {"d": decision, "s": admin.id, "i": plan_id},
    ).first()
    if not row:
        raise HTTPException(409, "Plan is not a draft or does not exist")
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) "
             "VALUES (:s, :a, 'outreach_plan', :i)"),
        {"s": admin.id, "a": f"outreach_plan:{decision}", "i": plan_id},
    )
    db.commit()
    return {"id": plan_id, "status": decision}
