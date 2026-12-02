"""Plain-Python rules for the new features: assignment, reminders, staff-entered values,
funnel, unanswered questions, CSV safety, status steps, PDF pages. No database, no network."""
from datetime import date, datetime

import pytest
from pydantic import ValidationError

from app.analytics.queries import conversion_funnel, csv_safe, group_questions, normalize_question, to_csv
from app.assignment import Candidate, pick_assignee
from app.reminders import build_drafts, friendly_date, missing_docs_message
from app.steps import StepIn, current_step
from app.verification.router import PdfRejected, file_sha256, pdf_page_count
from app.verification.rules import check_against_staff_values, run_document_checks

CHECKLIST = {
    "required_documents": ["ssc_marks", "inter_marks", "rank_card", "tc", "id_proof"],
    "optional_documents": ["caste_certificate"],
    "min_percentage": {"inter_marks": 45},
    "labels": {"ssc_marks": "SSC memo", "inter_marks": "Inter memo", "rank_card": "Rank card",
               "tc": "TC", "id_proof": "ID proof"},
}


# ---------------------------------------------------------------- assignment

def test_assign_course_specialist_with_lowest_load():
    staff = [Candidate(1, "counsellor", ("CSE", "IT"), 5), Candidate(2, "counsellor", ("cse",), 2),
             Candidate(3, "counsellor", ("ECE",), 0), Candidate(4, "admin", (), 0)]
    assert pick_assignee(staff, "CSE") == 2
    assert pick_assignee(staff, "c.s.e") == 2          # spelling differences ignored
    assert pick_assignee(staff, "ECE") == 3


def test_assign_falls_back_to_generalist_then_anyone_then_admin():
    staff = [Candidate(1, "counsellor", ("ECE",), 0), Candidate(2, "counsellor", (), 3),
             Candidate(3, "counsellor", (), 1)]
    assert pick_assignee(staff, "Mechanical") == 3     # generalists, lowest load
    assert pick_assignee(staff, None) == 3
    only_specialists = [Candidate(1, "counsellor", ("ECE",), 4), Candidate(2, "counsellor", ("IT",), 1)]
    assert pick_assignee(only_specialists, "CSE") == 2
    assert pick_assignee([Candidate(9, "admin", (), 0)], "CSE") == 9
    assert pick_assignee([], "CSE") is None


def test_assign_tie_breaks_on_lowest_id():
    staff = [Candidate(7, "counsellor", (), 1), Candidate(5, "counsellor", (), 1)]
    assert pick_assignee(staff, None) == 5


# ---------------------------------------------------------------- reminders

def test_friendly_date():
    today = date(2026, 12, 2)  # a Wednesday
    assert friendly_date(date(2026, 12, 4), today) == "Friday, 4 December 2026"
    assert friendly_date(today, today).startswith("today, Wednesday")
    assert friendly_date(date(2026, 12, 3), today).startswith("tomorrow, Thursday")


def test_missing_docs_message_counts_in_code():
    m = missing_docs_message("Asha Rao", ["SSC memo", "TC", "ID proof"])
    assert "3 documents are still missing" in m and "- TC" in m and m.startswith("Dear Asha Rao")
    assert "1 document is still missing" in missing_docs_message("A", ["TC"])


def test_build_drafts_missing_and_upcoming_steps():
    today = date(2026, 12, 2)
    applicants = [
        {"id": 1, "full_name": "Asha", "doc_types": ["ssc_marks", "inter_marks"]},
        {"id": 2, "full_name": "Ravi", "doc_types": ["ssc_marks", "inter_marks", "rank_card", "tc", "id_proof"]},
    ]
    steps = [
        {"applicant_id": 2, "step": "counselling", "status": "pending", "scheduled_date": date(2026, 12, 4), "note": "Hall B"},
        {"applicant_id": 2, "step": "fee", "status": "pending", "scheduled_date": date(2026, 12, 30), "note": None},  # too far
        {"applicant_id": 1, "step": "review", "status": "done", "scheduled_date": date(2026, 12, 3), "note": None},   # done
        {"applicant_id": 1, "step": "fee", "status": "pending", "scheduled_date": date(2026, 11, 30), "note": None},  # past
    ]
    drafts = build_drafts(applicants, steps, CHECKLIST, today, days_ahead=7)
    assert [(d.applicant_id, d.key) for d in drafts] == [
        (1, "missing:rank_card,tc,id_proof"), (2, "step:counselling:2026-12-04")]
    assert "3 documents are still missing" in drafts[0].body
    assert "counselling is on Friday, 4 December 2026" in drafts[1].body and "Hall B" in drafts[1].body


# ---------------------------------------------------------------- staff-entered values

def test_rank_compared_with_staff_value():
    assert check_against_staff_values("rank_card", {"rank": 1200}, {"staff_rank": 1200}) == []
    f = check_against_staff_values("rank_card", {"rank": 1290}, {"staff_rank": 1200})
    assert [x.code for x in f] == ["RANK_MISMATCH"] and f[0].severity == "error" and "1290" in f[0].detail
    assert [x.code for x in check_against_staff_values("rank_card", {"rank": None}, {"staff_rank": 1200})] == ["RANK_UNREADABLE"]
    assert check_against_staff_values("rank_card", {"rank": 5}, {"staff_rank": None}) == []  # nothing entered


def test_marks_compared_with_staff_value():
    assert check_against_staff_values("inter_marks", {"marks_obtained": 848}, {"staff_inter_marks": 848.0}) == []
    f = check_against_staff_values("inter_marks", {"marks_obtained": 948}, {"staff_inter_marks": 848})
    assert [x.code for x in f] == ["MARKS_DIFFER_FROM_STAFF"]
    f = check_against_staff_values("ssc_marks", {"marks_obtained": 500}, {"staff_ssc_marks": 501, "staff_inter_marks": 500})
    assert [x.code for x in f] == ["MARKS_DIFFER_FROM_STAFF"]
    # unreadable marks are already flagged by check_marks; no double flag
    assert check_against_staff_values("inter_marks", {"marks_obtained": None}, {"staff_inter_marks": 848}) == []


def test_run_document_checks_includes_staff_values():
    ex = {"document_type": "rank_card", "student_name": "Asha Rao", "rank": 99}
    _, flags = run_document_checks("rank_card", ex, "Asha Rao", CHECKLIST, staff_values={"staff_rank": 100})
    assert "RANK_MISMATCH" in {f.code for f in flags}


# ---------------------------------------------------------------- analytics

def test_conversion_funnel():
    f = conversion_funnel({"new": 5, "in_progress": 2, "applied": 2, "admitted": 1, "closed": 0})
    assert [(s["stage"], s["n"]) for s in f] == [("enquiry", 10), ("applied", 3), ("admitted", 1)]
    assert f[0]["pct_of_previous"] is None
    assert f[1]["pct_of_previous"] == 30.0 and f[2]["pct_of_previous"] == 33.3
    assert f[2]["pct_of_enquiries"] == 10.0
    empty = conversion_funnel({})
    assert all(s["n"] == 0 for s in empty) and empty[1]["pct_of_previous"] is None


def test_normalize_and_group_questions():
    assert normalize_question("  Do you offer MARINE engineering?? ") == "do you offer marine engineering"
    assert normalize_question("మెరైన్ కోర్సు ఉందా?") == "మెరైన్ కోర్సు ఉందా"
    t1, t2, t3 = datetime(2026, 11, 1), datetime(2026, 11, 2), datetime(2026, 11, 3)
    rows = [("Do you offer marine engineering?", t1), ("do you offer Marine Engineering", t3),
            ("Is there a bus to Anakapalle?", t2), ("", t2)]
    g = group_questions(rows)
    assert g[0]["count"] == 2 and g[0]["question"] == "do you offer Marine Engineering" and g[0]["last_asked"] == t3
    assert g[1]["count"] == 1 and len(g) == 2


@pytest.mark.parametrize("v,out", [
    ("=HYPERLINK(\"http://x\")", "'=HYPERLINK(\"http://x\")"), ("+91 98765", "'+91 98765"),
    ("-2+3", "'-2+3"), ("@SUM(A1)", "'@SUM(A1)"), ("Asha", "Asha"), (None, ""), (42, "42"),
])
def test_csv_safe(v, out):
    assert csv_safe(v) == out


def test_to_csv_has_bom_and_escapes():
    out = to_csv(["name", "q"], [["=cmd", "a,b"], ["తెలుగు", None]])
    assert out.startswith("﻿name,q")
    assert "'=cmd" in out and '"a,b"' in out and "తెలుగు" in out


# ---------------------------------------------------------------- steps

def test_step_validation():
    StepIn(status="done", completed_date=date(2026, 1, 1))
    StepIn(status="pending", scheduled_date=date(2030, 1, 1), note="Bring originals")
    with pytest.raises(ValidationError):
        StepIn(status="pending", completed_date=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        StepIn(status="done", completed_date=date(2999, 1, 1))
    with pytest.raises(ValidationError):
        StepIn(status="admitted")
    with pytest.raises(ValidationError):
        StepIn(status="pending", note="x" * 301)


def test_current_step():
    steps = [{"step": s, "status": st} for s, st in
             [("documents", "done"), ("review", "in_progress"), ("counselling", "pending"), ("fee", "pending")]]
    assert current_step(steps) == "review"
    assert current_step([{"step": "fee", "status": "done"}]) is None


# ---------------------------------------------------------------- documents

def _pdf(pages: int, password: str | None = None) -> bytes:
    import io

    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    if password:
        w.encrypt(password)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_pdf_page_count():
    assert pdf_page_count(_pdf(3)) == 3
    assert pdf_page_count(b"%PDF-1.4 garbage") is None  # unreadable: let the AI try, staff review
    with pytest.raises(PdfRejected):
        pdf_page_count(_pdf(1, password="secret"))


def test_sha256_is_stable():
    assert file_sha256(b"abc") == file_sha256(b"abc") != file_sha256(b"abd")
