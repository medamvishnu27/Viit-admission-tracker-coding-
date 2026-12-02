"""Document rule checks. PLAIN PYTHON ONLY: the AI reads fields, this code does all comparisons
and maths. Every result is a Flag for staff to review; nothing here decides admission."""
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

CHECKLIST_PATH = Path("data/checklist.json")

MARKS_DOC_TYPES = {"ssc_marks", "inter_marks"}


@dataclass(frozen=True)
class Flag:
    code: str
    severity: str  # info | warning | error
    detail: str


@lru_cache
def load_checklist(path: str = str(CHECKLIST_PATH)) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def allowed_doc_types(checklist: dict) -> list[str]:
    return list(checklist["required_documents"]) + list(checklist.get("optional_documents", []))


# ---------- names ----------

def normalize_name(name: str) -> str:
    name = re.sub(r"[^a-z\s]", " ", name.lower())
    return " ".join(name.split())


def name_similarity(a: str, b: str) -> float:
    """0..1. Word order is ignored ('Reddy Vishnu' == 'Vishnu Reddy')."""
    ta, tb = sorted(normalize_name(a).split()), sorted(normalize_name(b).split())
    if not ta or not tb:
        return 0.0
    return SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()


def check_name(applicant_name: str, document_name: str | None) -> list[Flag]:
    if not document_name or not normalize_name(document_name):
        return [Flag("NAME_UNREADABLE", "warning", "Student name could not be read from the document.")]
    sim = name_similarity(applicant_name, document_name)
    if sim >= 0.9:
        return []
    if sim >= 0.7:
        return [Flag(
            "NAME_MISMATCH", "warning",
            f"Name on document '{document_name}' is close to but not the same as "
            f"applicant name '{applicant_name}' (match {sim:.0%}).",
        )]
    return [Flag(
        "NAME_MISMATCH", "error",
        f"Name on document '{document_name}' does not match applicant name "
        f"'{applicant_name}' (match {sim:.0%}).",
    )]


# ---------- marks ----------

def check_subject_totals(extracted: dict) -> tuple[float | None, list[Flag]]:
    """Add up the subject table in Python. Returns (sum of subject maximums or None, flags)."""
    rows = extracted.get("subject_marks") or []
    if not rows:
        return None, []
    maxes = [r.get("max_marks") for r in rows]
    secured = [r.get("secured_marks") for r in rows]
    if any(v is None for v in maxes + secured):
        return None, [Flag(
            "SUBJECT_TABLE_INCOMPLETE", "info",
            "Some subject marks could not be read, so totals were not cross-checked.",
        )]
    sum_max, sum_secured = sum(maxes), sum(secured)
    flags: list[Flag] = []
    printed_total = extracted.get("marks_obtained")
    if printed_total is not None and abs(sum_secured - printed_total) > 0.01:
        flags.append(Flag(
            "MARKS_TOTAL_MISMATCH", "error",
            f"Subject marks add up to {sum_secured:g} but the printed total is {printed_total:g}.",
        ))
    return sum_max, flags


def check_marks(
    obtained: float | None, maximum: float | None, min_percentage: float | None = None
) -> tuple[float | None, list[Flag]]:
    if obtained is None or maximum is None:
        return None, [Flag("MARKS_UNREADABLE", "warning", "Marks could not be read from the document.")]
    if maximum <= 0 or obtained < 0 or obtained > maximum:
        return None, [Flag(
            "MARKS_OUT_OF_RANGE", "error",
            f"Marks look wrong: obtained {obtained:g} out of {maximum:g}.",
        )]
    pct = round(obtained / maximum * 100, 2)
    flags: list[Flag] = []
    if min_percentage is not None and pct < min_percentage:
        flags.append(Flag(
            "BELOW_MIN_PERCENTAGE", "warning",
            f"Percentage {pct:.2f}% is below the listed minimum of {min_percentage:g}%. "
            "Staff to decide.",
        ))
    return pct, flags


# ---------- dates ----------

_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y")


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def check_dob(value: str | None, today: date | None = None) -> list[Flag]:
    if not value:
        return []
    today = today or date.today()
    dob = parse_date(value)
    if dob is None:
        return [Flag("DOB_UNREADABLE", "info", f"Date of birth '{value}' is not in a readable format.")]
    age = (today - dob).days / 365.25
    if age < 15 or age > 30:
        return [Flag("DOB_IMPLAUSIBLE", "warning", f"Date of birth {dob:%d-%m-%Y} gives age {age:.0f}.")]
    return []


def check_year_of_passing(year: int | None, today: date | None = None) -> list[Flag]:
    if year is None:
        return []
    this_year = (today or date.today()).year
    if year > this_year:
        return [Flag("YEAR_IN_FUTURE", "error", f"Year of passing {year} is in the future.")]
    if year < this_year - 8:
        return [Flag("YEAR_TOO_OLD", "warning", f"Year of passing {year} is more than 8 years ago.")]
    return []


# ---------- document-level and applicant-level ----------

def check_doc_type(declared: str, detected: str | None) -> list[Flag]:
    if detected and detected not in ("unknown", declared):
        return [Flag(
            "DOC_TYPE_MISMATCH", "warning",
            f"Uploaded as '{declared}' but the document looks like '{detected}'.",
        )]
    return []


# ---------- compare with values staff typed in from official lists ----------

STAFF_COMPARE_CODES = ("RANK_MISMATCH", "RANK_UNREADABLE", "MARKS_DIFFER_FROM_STAFF")
_STAFF_MARKS_FIELD = {"inter_marks": "staff_inter_marks", "ssc_marks": "staff_ssc_marks"}


def check_against_staff_values(doc_type: str, extracted: dict, staff_values: dict) -> list[Flag]:
    """staff_values: {"staff_rank", "staff_inter_marks", "staff_ssc_marks"} (None = not entered).
    Exact comparison in Python. A difference is a flag for staff, never a decision."""
    flags: list[Flag] = []
    if doc_type == "rank_card" and staff_values.get("staff_rank") is not None:
        expected = int(staff_values["staff_rank"])
        read = extracted.get("rank")
        if read is None:
            flags.append(Flag("RANK_UNREADABLE", "warning",
                              f"Rank could not be read from the rank card (staff entered {expected})."))
        elif int(read) != expected:
            flags.append(Flag("RANK_MISMATCH", "error",
                              f"Rank on the rank card is {int(read)} but staff entered {expected}."))
    field = _STAFF_MARKS_FIELD.get(doc_type)
    if field and staff_values.get(field) is not None:
        expected_m = float(staff_values[field])
        read_m = extracted.get("marks_obtained")
        if read_m is not None and abs(float(read_m) - expected_m) > 0.01:
            flags.append(Flag("MARKS_DIFFER_FROM_STAFF", "error",
                              f"Total marks on the memo are {float(read_m):g} but staff entered {expected_m:g}."))
    return flags


def missing_documents(required: list[str], uploaded_types: set[str] | list[str]) -> list[str]:
    have = set(uploaded_types)
    return [d for d in required if d not in have]


def run_document_checks(
    doc_type: str,
    extracted: dict,
    applicant_name: str,
    checklist: dict,
    today: date | None = None,
    staff_values: dict | None = None,
) -> tuple[float | None, list[Flag]]:
    """Run every rule for one document. Returns (percentage or None, flags)."""
    flags: list[Flag] = []
    flags += check_against_staff_values(doc_type, extracted, staff_values or {})
    flags += check_doc_type(doc_type, extracted.get("document_type"))
    flags += check_name(applicant_name, extracted.get("student_name"))

    pct = None
    if doc_type in MARKS_DOC_TYPES:
        min_pct = checklist.get("min_percentage", {}).get(doc_type)
        maximum = extracted.get("maximum_marks")
        derived_max, tflags = check_subject_totals(extracted)
        flags += tflags
        if derived_max is not None:
            if maximum is None:
                maximum = derived_max
                flags.append(Flag(
                    "MAX_MARKS_DERIVED", "info",
                    f"Maximum marks {derived_max:g} was added up from the subject table "
                    "(no total maximum is printed).",
                ))
            elif abs(maximum - derived_max) > 0.01:
                flags.append(Flag(
                    "MAX_MARKS_MISMATCH", "warning",
                    f"Printed maximum {maximum:g} differs from the subject maximums total {derived_max:g}.",
                ))
        pct, mflags = check_marks(extracted.get("marks_obtained"), maximum, min_pct)
        flags += mflags
        flags += check_year_of_passing(extracted.get("year_of_passing"), today)

    flags += check_dob(extracted.get("date_of_birth"), today)
    return pct, flags
