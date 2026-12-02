from datetime import date

from app.verification.rules import (
    check_dob, check_doc_type, check_marks, check_name, check_year_of_passing,
    missing_documents, name_similarity, parse_date, run_document_checks,
)

CHECKLIST = {"required_documents": ["ssc_marks", "inter_marks"], "min_percentage": {"inter_marks": 45}}
TODAY = date(2026, 11, 28)


def codes(flags):
    return [f.code for f in flags]


def test_name_match_ignores_order_case_punctuation():
    assert name_similarity("Vishnu Vardhan Reddy", "REDDY, VISHNU VARDHAN") == 1.0
    assert check_name("Vishnu Vardhan Reddy", "reddy vishnu vardhan") == []


def test_name_mismatch_levels():
    assert check_name("Anil Kumar", "Sunita Devi")[0].severity == "error"
    assert check_name("Vishnu Vardhan Reddy", None)[0].code == "NAME_UNREADABLE"


def test_marks_percentage_is_python_maths():
    pct, flags = check_marks(870, 1000, 45)
    assert pct == 87.0 and flags == []
    pct, flags = check_marks(430, 1000, 45)
    assert pct == 43.0 and codes(flags) == ["BELOW_MIN_PERCENTAGE"]
    pct, flags = check_marks(450, 1000, 45)  # exactly at minimum is fine
    assert pct == 45.0 and flags == []


def test_marks_out_of_range():
    assert codes(check_marks(1100, 1000)[1]) == ["MARKS_OUT_OF_RANGE"]
    assert codes(check_marks(-1, 1000)[1]) == ["MARKS_OUT_OF_RANGE"]
    assert codes(check_marks(50, 0)[1]) == ["MARKS_OUT_OF_RANGE"]
    assert codes(check_marks(None, 1000)[1]) == ["MARKS_UNREADABLE"]


def test_missing_documents():
    assert missing_documents(["a", "b", "c"], {"b"}) == ["a", "c"]
    assert missing_documents(["a"], ["a"]) == []


def test_dates():
    assert parse_date("05/08/2008") == date(2008, 8, 5)
    assert parse_date("2008-08-05") == date(2008, 8, 5)
    assert parse_date("garbage") is None
    assert check_dob("05/08/2008", TODAY) == []
    assert codes(check_dob("05/08/2020", TODAY)) == ["DOB_IMPLAUSIBLE"]
    assert codes(check_dob("not a date", TODAY)) == ["DOB_UNREADABLE"]


def test_year_of_passing():
    assert check_year_of_passing(2025, TODAY) == []
    assert codes(check_year_of_passing(2030, TODAY)) == ["YEAR_IN_FUTURE"]
    assert codes(check_year_of_passing(2010, TODAY)) == ["YEAR_TOO_OLD"]


def test_doc_type_mismatch():
    assert check_doc_type("inter_marks", "inter_marks") == []
    assert check_doc_type("inter_marks", "unknown") == []
    assert codes(check_doc_type("inter_marks", "tc")) == ["DOC_TYPE_MISMATCH"]


def test_full_document_check_clean_and_bad():
    good = {"document_type": "inter_marks", "student_name": "Asha Rao", "marks_obtained": 900,
            "maximum_marks": 1000, "year_of_passing": 2026, "date_of_birth": "01/02/2008"}
    pct, flags = run_document_checks("inter_marks", good, "Asha Rao", CHECKLIST, TODAY)
    assert pct == 90.0 and flags == []

    bad = dict(good, student_name="Someone Else", marks_obtained=1200)
    pct, flags = run_document_checks("inter_marks", bad, "Asha Rao", CHECKLIST, TODAY)
    assert pct is None
    assert set(codes(flags)) == {"NAME_MISMATCH", "MARKS_OUT_OF_RANGE"}
