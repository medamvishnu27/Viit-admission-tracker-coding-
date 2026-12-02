"""Applicant status steps: Documents -> Review -> Counselling -> Fee.

Staff set each step's status and dates; students only read them. A step is information for the
student, not an admission decision (staff make those outside this system's AI).
"""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import Staff, get_current_staff
from app.db.session import get_db

router = APIRouter(tags=["steps"])

STEPS = ("documents", "review", "counselling", "fee")
STEP_TITLES = {"documents": "Documents", "review": "Review", "counselling": "Counselling", "fee": "Fee"}
StepName = Literal["documents", "review", "counselling", "fee"]


class StepIn(BaseModel):
    status: Literal["pending", "in_progress", "done"]
    scheduled_date: date | None = None
    completed_date: date | None = None
    note: str | None = Field(default=None, max_length=300)  # the student sees this

    @model_validator(mode="after")
    def _dates(self):
        if self.completed_date and self.status != "done":
            raise ValueError("completed_date is only allowed when the step is done")
        if self.completed_date and self.completed_date > date.today():
            raise ValueError("completed_date cannot be in the future")
        return self


def load_steps(db: Session, applicant_id: int) -> list[dict]:
    """Always returns the four steps in order; steps staff never touched are 'pending'."""
    rows = {r["step"]: dict(r) for r in db.execute(
        text("SELECT step, status, scheduled_date, completed_date, note, updated_at "
             "FROM applicant_steps WHERE applicant_id = :a"),
        {"a": applicant_id},
    ).mappings().all()}
    return [
        {"step": s, "title": STEP_TITLES[s], **rows.get(s, {
            "status": "pending", "scheduled_date": None, "completed_date": None, "note": None, "updated_at": None})}
        for s in STEPS
    ]


def current_step(steps: list[dict]) -> str | None:
    """The first step that is not done (None when everything is done)."""
    return next((s["step"] for s in steps if s["status"] != "done"), None)


@router.get("/applicants/{applicant_id}/steps")
def get_steps(applicant_id: int, staff: Staff = Depends(get_current_staff), db: Session = Depends(get_db)):
    if not db.execute(text("SELECT 1 FROM applicants WHERE id = :a"), {"a": applicant_id}).first():
        raise HTTPException(404, "Applicant not found")
    return load_steps(db, applicant_id)


@router.put("/applicants/{applicant_id}/steps/{step}")
def set_step(
    applicant_id: int,
    step: StepName,
    body: StepIn,
    staff: Staff = Depends(get_current_staff),
    db: Session = Depends(get_db),
):
    if not db.execute(text("SELECT 1 FROM applicants WHERE id = :a"), {"a": applicant_id}).first():
        raise HTTPException(404, "Applicant not found")
    completed = body.completed_date or (date.today() if body.status == "done" else None)
    db.execute(
        text(
            "INSERT INTO applicant_steps (applicant_id, step, status, scheduled_date, completed_date, note, "
            "updated_by, updated_at) VALUES (:a, :s, :st, :sd, :cd, :n, :u, now()) "
            "ON CONFLICT (applicant_id, step) DO UPDATE SET status = EXCLUDED.status, "
            "scheduled_date = EXCLUDED.scheduled_date, completed_date = EXCLUDED.completed_date, "
            "note = EXCLUDED.note, updated_by = EXCLUDED.updated_by, updated_at = now()"
        ),
        {"a": applicant_id, "s": step, "st": body.status, "sd": body.scheduled_date, "cd": completed,
         "n": (body.note or "").strip() or None, "u": staff.id},
    )
    db.execute(
        text("INSERT INTO audit_log (staff_id, action, entity, entity_id) VALUES (:s, :a, 'applicant', :i)"),
        {"s": staff.id, "a": f"set_step:{step}:{body.status}", "i": applicant_id},
    )
    db.commit()
    return load_steps(db, applicant_id)
