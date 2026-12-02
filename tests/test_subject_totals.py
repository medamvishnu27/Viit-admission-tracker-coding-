"""Two-year memo like the AP Intermediate format. All numbers below are INVENTED test data."""
from datetime import date

from app.verification.rules import check_subject_totals, run_document_checks

TODAY = date(2026, 11, 28)
CHECKLIST = {"required_documents": ["inter_marks"], "min_percentage": {"inter_marks": 45}}


def row(subject, mx, sec):
    return {"subject": subject, "max_marks": mx, "secured_marks": sec}


def fake_memo(total=800):
    # maxes add to 1000; secured add to 800
    return {
        "document_type": "inter_marks",
        "student_name": "Test Student",
        "marks_obtained": total,
        "maximum_marks": None,
        "year_of_passing": 2026,
        "subject_marks": [
            row("ENGLISH (I Year)", 100, 80), row("ENGLISH (II Year)", 100, 80),
            row("MATHS (I Year)", 200, 160), row("MATHS (II Year)", 200, 160),
            row("PHYSICS (I Year)", 100, 80), row("PHYSICS (II Year)", 100, 80),
            row("CHEMISTRY (I Year)", 100, 80), row("CHEMISTRY (II Year)", 100, 80),
        ],
    }


def codes(flags):
    return [f.code for f in flags]


def test_totals_add_up_and_max_is_derived():
    s, flags = check_subject_totals(fake_memo())
    assert s == 1000 and flags == []
    pct, flags = run_document_checks("inter_marks", fake_memo(), "Test Student", CHECKLIST, TODAY)
    assert pct == 80.0
    assert codes(flags) == ["MAX_MARKS_DERIVED"]


def test_altered_total_is_flagged_as_error():
    pct, flags = run_document_checks("inter_marks", fake_memo(total=950), "Test Student", CHECKLIST, TODAY)
    assert "MARKS_TOTAL_MISMATCH" in codes(flags)
    assert [f for f in flags if f.code == "MARKS_TOTAL_MISMATCH"][0].severity == "error"


def test_incomplete_table_is_not_a_false_alarm():
    memo = fake_memo()
    memo["subject_marks"][2]["secured_marks"] = None
    s, flags = check_subject_totals(memo)
    assert s is None and codes(flags) == ["SUBJECT_TABLE_INCOMPLETE"]


def test_printed_max_that_disagrees_is_warned():
    memo = fake_memo()
    memo["maximum_marks"] = 600
    _, flags = run_document_checks("inter_marks", memo, "Test Student", CHECKLIST, TODAY)
    assert "MAX_MARKS_MISMATCH" in codes(flags)


def test_no_subject_table_keeps_old_behaviour():
    memo = {"document_type": "inter_marks", "student_name": "Test Student",
            "marks_obtained": 800, "maximum_marks": None, "year_of_passing": 2026}
    pct, flags = run_document_checks("inter_marks", memo, "Test Student", CHECKLIST, TODAY)
    assert pct is None and "MARKS_UNREADABLE" in codes(flags)
