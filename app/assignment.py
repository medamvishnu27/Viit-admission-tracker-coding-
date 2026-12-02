"""Hand-off assignment and response deadlines. Plain Python rules, no AI.

A new hand-off is assigned to the active counsellor who handles that course and has the fewest
open hand-offs. Anyone can still claim it; assignment only says whose turn it is.
"""
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Candidate:
    id: int
    role: str
    courses: tuple[str, ...]  # empty = handles any course
    open_load: int


def _norm(course: str | None) -> str:
    return "".join(ch for ch in (course or "").lower() if ch.isalnum())


def handles(candidate: Candidate, course: str | None) -> bool:
    c = _norm(course)
    return bool(c) and any(_norm(x) == c for x in candidate.courses)


def pick_assignee(candidates: list[Candidate], course: str | None) -> int | None:
    """1) counsellors listed for this course, 2) counsellors with no course list (generalists),
    3) any counsellor, 4) admins. Within a group: fewest open hand-offs, then lowest id."""
    counsellors = [c for c in candidates if c.role == "counsellor"]
    groups = [
        [c for c in counsellors if handles(c, course)],
        [c for c in counsellors if not c.courses],
        counsellors,
        [c for c in candidates if c.role == "admin"],
    ]
    for group in groups:
        if group:
            return min(group, key=lambda c: (c.open_load, c.id)).id
    return None


def load_candidates(db: Session) -> list[Candidate]:
    rows = db.execute(
        text(
            "SELECT u.id, u.role, u.courses, "
            "(SELECT count(*) FROM handoffs h WHERE h.status <> 'resolved' "
            " AND COALESCE(h.claimed_by, h.assigned_to) = u.id) AS open_load "
            "FROM staff_users u WHERE u.active"
        )
    ).all()
    return [Candidate(r[0], r[1], tuple(r[2] or ()), int(r[3])) for r in rows]


def auto_assign(db: Session, handoff_id: int, course: str | None) -> int | None:
    staff_id = pick_assignee(load_candidates(db), course)
    if staff_id is not None:
        db.execute(
            text("UPDATE handoffs SET assigned_to = :s, assigned_at = now() WHERE id = :i"),
            {"s": staff_id, "i": handoff_id},
        )
    return staff_id


def mark_responded(db: Session, enquiry_id: int | None) -> None:
    """A reply was drafted for this enquiry: its open hand-offs are no longer 'unanswered'."""
    if enquiry_id is None:
        return
    db.execute(
        text("UPDATE handoffs SET responded_at = now() WHERE enquiry_id = :e "
             "AND responded_at IS NULL AND status <> 'resolved'"),
        {"e": enquiry_id},
    )
