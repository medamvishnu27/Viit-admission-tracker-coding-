"""Analytics numbers. All counting and percentages happen in SQL/Python, never in the AI."""
import csv
import io
import unicodedata

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings

# Hand-off reasons that mean "the FAQ had no answer" (not "user wanted a person" or an outage).
UNANSWERED_REASONS = ("low_confidence", "model_unsure")


def pct(part: int, whole: int) -> float | None:
    """Percentage rounded to 1 decimal, or None when there is nothing to divide by."""
    if not whole:
        return None
    return round(part / whole * 100, 1)


def _breakdown(db: Session, column_expr: str, days: int) -> list[dict]:
    # column_expr is one of the fixed expressions below, never user input
    rows = db.execute(
        text(
            f"SELECT {column_expr} AS label, count(*) AS enquiries, "
            "count(*) FILTER (WHERE status IN ('applied','admitted')) AS applied, "
            "count(*) FILTER (WHERE status = 'admitted') AS admitted "
            "FROM enquiries WHERE created_at >= now() - make_interval(days => :d) "
            "GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 15"
        ),
        {"d": days},
    ).mappings().all()
    return [
        {**dict(r), "conversion_pct": pct(r["admitted"], r["enquiries"])} for r in rows
    ]


def summary(db: Session, days: int = 30) -> dict:
    days = min(max(days, 1), 365)
    total = db.execute(
        text("SELECT count(*) FROM enquiries WHERE created_at >= now() - make_interval(days => :d)"),
        {"d": days},
    ).scalar_one()
    admitted = db.execute(
        text("SELECT count(*) FROM enquiries WHERE status = 'admitted' "
             "AND created_at >= now() - make_interval(days => :d)"),
        {"d": days},
    ).scalar_one()
    sessions = db.execute(
        text("SELECT count(DISTINCT session_id) FROM conversations "
             "WHERE created_at >= now() - make_interval(days => :d)"),
        {"d": days},
    ).scalar_one()
    handoffs = db.execute(
        text("SELECT count(*) FROM handoffs WHERE created_at >= now() - make_interval(days => :d)"),
        {"d": days},
    ).scalar_one()
    handoff_sessions = db.execute(
        text("SELECT count(DISTINCT session_id) FROM handoffs "
             "WHERE created_at >= now() - make_interval(days => :d)"),
        {"d": days},
    ).scalar_one()
    open_handoffs = db.execute(text("SELECT count(*) FROM handoffs WHERE status = 'open'")).scalar_one()
    overdue_handoffs = db.execute(
        text("SELECT count(*) FROM handoffs WHERE status <> 'resolved' AND responded_at IS NULL "
             "AND created_at < now() - make_interval(hours => :h)"),
        {"h": get_settings().handoff_sla_hours},
    ).scalar_one()
    pending_flags = db.execute(
        text("SELECT count(*) FROM verification_flags WHERE review_status = 'pending'")
    ).scalar_one()
    pending_messages = db.execute(
        text("SELECT count(*) FROM outbound_messages WHERE status = 'pending'")
    ).scalar_one()

    funnel = db.execute(
        text("SELECT status AS label, count(*) AS n FROM enquiries "
             "WHERE created_at >= now() - make_interval(days => :d) GROUP BY 1"),
        {"d": days},
    ).mappings().all()
    order = ["new", "in_progress", "applied", "admitted", "closed"]
    funnel_map = {r["label"]: r["n"] for r in funnel}

    daily = db.execute(
        text("SELECT to_char(date_trunc('day', created_at), 'YYYY-MM-DD') AS day, count(*) AS n "
             "FROM enquiries WHERE created_at >= now() - make_interval(days => :d) "
             "GROUP BY 1 ORDER BY 1"),
        {"d": days},
    ).mappings().all()
    reasons = db.execute(
        text("SELECT reason AS label, count(*) AS n FROM handoffs "
             "WHERE created_at >= now() - make_interval(days => :d) GROUP BY 1 ORDER BY 2 DESC"),
        {"d": days},
    ).mappings().all()

    return {
        "days": days,
        "totals": {
            "enquiries": total,
            "admitted": admitted,
            "conversion_pct": pct(admitted, total),
            "chat_sessions": sessions,
            "handoffs": handoffs,
            "handoff_sessions": handoff_sessions,
            "handoff_rate_pct": pct(handoff_sessions, sessions),
            "open_handoffs": open_handoffs,
            "overdue_handoffs": overdue_handoffs,
            "pending_flags": pending_flags,
            "pending_messages": pending_messages,
        },
        "by_source": _breakdown(db, "source", days),
        "by_region": _breakdown(db, "COALESCE(NULLIF(trim(region), ''), 'Unknown')", days),
        "by_course": _breakdown(db, "COALESCE(NULLIF(trim(course_interest), ''), 'Not stated')", days),
        "funnel": [{"label": k, "n": funnel_map.get(k, 0)} for k in order],
        "conversion_funnel": conversion_funnel(funnel_map),
        "daily": [dict(r) for r in daily],
        "handoff_reasons": [dict(r) for r in reasons],
    }


# ---------------------------------------------------------------- conversion funnel

def conversion_funnel(status_counts: dict[str, int]) -> list[dict]:
    """Enquiry -> Applied -> Admitted. An admitted enquiry also counts as applied.
    'Closed' enquiries count only as enquiries (we do not know how far they got)."""
    enquiries = sum(status_counts.values())
    applied = status_counts.get("applied", 0) + status_counts.get("admitted", 0)
    admitted = status_counts.get("admitted", 0)
    stages = [("enquiry", "Enquiry", enquiries), ("applied", "Applied", applied), ("admitted", "Admitted", admitted)]
    out, prev = [], None
    for key, title, n in stages:
        out.append({"stage": key, "label": title, "n": n,
                    "pct_of_previous": None if prev is None else pct(n, prev),
                    "pct_of_enquiries": pct(n, enquiries)})
        prev = n
    return out


# ---------------------------------------------------------------- unanswered questions

def normalize_question(q: str) -> str:
    """Group the same question typed slightly differently: case, punctuation, spaces.
    Only punctuation and symbols are removed, so Telugu vowel signs (combining marks) survive."""
    q = "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in q.lower())
    return " ".join(q.split())[:200]


def group_questions(rows: list[tuple[str, object]], top: int = 15) -> list[dict]:
    """rows: (question, created_at). Returns the most frequent questions, newest wording shown."""
    groups: dict[str, dict] = {}
    for question, created_at in rows:
        key = normalize_question(question or "")
        if not key:
            continue
        g = groups.setdefault(key, {"question": question.strip(), "count": 0, "last_asked": created_at})
        g["count"] += 1
        if created_at and (g["last_asked"] is None or created_at > g["last_asked"]):
            g["last_asked"], g["question"] = created_at, question.strip()
    return sorted(groups.values(), key=lambda g: (-g["count"], str(g["question"])))[:top]


def unanswered_questions(db: Session, days: int = 30, top: int = 15) -> list[dict]:
    days = min(max(days, 1), 365)
    rows = db.execute(
        text("SELECT last_question, created_at FROM handoffs WHERE reason = ANY(:r) "
             "AND last_question IS NOT NULL AND created_at >= now() - make_interval(days => :d) "
             "ORDER BY id DESC LIMIT 5000"),
        {"r": list(UNANSWERED_REASONS), "d": days},
    ).all()
    return group_questions([(r[0], r[1]) for r in rows], top)


# ---------------------------------------------------------------- chat quality (weekly)

def quality_weekly(db: Session, weeks: int = 8) -> list[dict]:
    """Per ISO week: answers, low-confidence answers, hand-offs for 'not in FAQ', thumbs up/down."""
    s = get_settings()
    weeks = min(max(weeks, 1), 52)
    rows = db.execute(
        text(
            "SELECT to_char(date_trunc('week', c.created_at), 'YYYY-MM-DD') AS week, "
            "count(*) AS answers, "
            "count(*) FILTER (WHERE c.confidence IS NOT NULL AND c.confidence < :low) AS low_confidence, "
            "count(*) FILTER (WHERE c.handed_off) AS handed_off, "
            "count(f.id) FILTER (WHERE f.rating = 'up') AS thumbs_up, "
            "count(f.id) FILTER (WHERE f.rating = 'down') AS thumbs_down, "
            "count(*) FILTER (WHERE c.lang = 'te') AS telugu "
            "FROM conversations c LEFT JOIN chat_feedback f ON f.conversation_id = c.id "
            "WHERE c.role = 'assistant' AND c.created_at >= date_trunc('week', now()) - make_interval(weeks => :w) "
            "GROUP BY 1 ORDER BY 1 DESC"
        ),
        {"low": s.retrieval_min_score + s.quality_margin, "w": weeks - 1},
    ).mappings().all()
    out = []
    for r in rows:
        rated = r["thumbs_up"] + r["thumbs_down"]
        out.append({**dict(r), "low_confidence_pct": pct(r["low_confidence"], r["answers"]),
                    "satisfaction_pct": pct(r["thumbs_up"], rated)})
    return out


def quality_week_items(db: Session, week_start: str, limit: int = 100) -> list[dict]:
    """Questions from one week that need attention: low confidence, handed off for 'not in FAQ',
    or rated thumbs-down. The question is the visitor's last message before the answer."""
    s = get_settings()
    rows = db.execute(
        text(
            "SELECT c.id, c.created_at, c.confidence, c.handed_off, c.lang, c.message AS answer, "
            "f.rating, f.comment, "
            "(SELECT u.message FROM conversations u WHERE u.session_id = c.session_id AND u.role = 'user' "
            " AND u.id < c.id ORDER BY u.id DESC LIMIT 1) AS question "
            "FROM conversations c LEFT JOIN chat_feedback f ON f.conversation_id = c.id "
            "WHERE c.role = 'assistant' "
            "AND c.created_at >= CAST(:w AS date) AND c.created_at < CAST(:w AS date) + 7 "
            "AND ((c.confidence IS NOT NULL AND c.confidence < :low) OR f.rating = 'down' "
            "     OR (c.handed_off AND c.confidence IS NOT NULL)) "
            "ORDER BY (f.rating = 'down') DESC NULLS LAST, c.confidence NULLS FIRST, c.id DESC LIMIT :n"
        ),
        {"w": week_start, "low": s.retrieval_min_score + s.quality_margin, "n": min(max(limit, 1), 300)},
    ).mappings().all()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- CSV export

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value) -> str:
    """Stop spreadsheet formula injection: names and questions come from the public chat."""
    if value is None:
        return ""
    v = str(value)
    if v.startswith(_FORMULA_START):
        return "'" + v
    return v


def to_csv(headers: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow([csv_safe(c) for c in r])
    return "﻿" + buf.getvalue()  # BOM so Excel opens Telugu text correctly


def summary_csv(data: dict, unanswered: list[dict]) -> str:
    """Aggregate numbers only (no personal data)."""
    rows: list[list] = [["period_days", "", data["days"], "", "", ""]]
    for k, v in data["totals"].items():
        rows.append(["total", k, v, "", "", ""])
    for st in data["conversion_funnel"]:
        rows.append(["funnel", st["label"], st["n"], "", "", st["pct_of_enquiries"]])
    for section in ("by_source", "by_region", "by_course"):
        for x in data[section]:
            rows.append([section, x["label"], x["enquiries"], x["applied"], x["admitted"], x["conversion_pct"]])
    for x in data["handoff_reasons"]:
        rows.append(["handoff_reason", x["label"], x["n"], "", "", ""])
    for q in unanswered:
        rows.append(["unanswered_question", q["question"], q["count"], "", "", ""])
    return to_csv(["section", "label", "count", "applied", "admitted", "pct"], rows)


def enquiries_csv(db: Session, days: int) -> str:
    """Row-level export (contains contact details): admin only, audited by the caller."""
    days = min(max(days, 1), 365)
    rows = db.execute(
        text("SELECT id, created_at, name, phone, email, course_interest, source, region, status "
             "FROM enquiries WHERE created_at >= now() - make_interval(days => :d) ORDER BY id"),
        {"d": days},
    ).all()
    return to_csv(["id", "created_at", "name", "phone", "email", "course_interest", "source", "region", "status"],
                  [list(r) for r in rows])
