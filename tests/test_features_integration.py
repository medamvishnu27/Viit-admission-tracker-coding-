"""End-to-end tests for: WhatsApp, Telugu chat, reminders, hand-off assignment + 24 h deadline,
applicant status steps, document duplicates / multi-page PDFs / staff-entered values,
analytics funnel + unanswered + CSV, chat feedback + quality view, staff FAQ entries.
Real Postgres, Gemini mocked. All data below is invented."""
import io
import os
from datetime import date, timedelta

import pytest

from tests.test_api_integration import (  # noqa: F401  (pytest fixtures are used by name)
    Hit,
    _login,
    _seed_staff,
    _student,
    client,
    env,
    mocks,
    png,
    tokens,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run"
)


def _pdf(pages: int, password: str | None = None) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    if password:
        w.encrypt(password)
    w.add_metadata({"/Title": os.urandom(6).hex()})  # unique bytes per call
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _sql(env, q, **params):
    from sqlalchemy import text

    with env.begin() as c:
        return c.execute(text(q), params)


# ------------------------------------------------------------------ chat feedback + Telugu

def test_chat_feedback_and_quality_view(client, mocks, tokens):
    mocks.update(hits=[Hit(0.9)], answer="Tuition for CSE is Rs. 1,00,000 per year.")
    r = client.post("/chat", json={"session_id": "fb-session-1", "message": "CSE fee?"}).json()
    mid = r["message_id"]
    assert mid and r["lang"] == "en"

    fb = lambda **k: client.post("/chat/feedback", json={"session_id": "fb-session-1", "message_id": mid, **k})  # noqa: E731
    assert fb(rating="up").status_code == 200
    assert fb(rating="down", comment="Wanted hostel fee too").status_code == 200  # vote can change
    assert client.post("/chat/feedback", json={"session_id": "someone-else-1", "message_id": mid, "rating": "up"}).status_code == 404
    assert fb(rating="meh").status_code == 422

    # a low-confidence answer that still went through
    mocks.update(hits=[Hit(0.58)], answer="Classes begin in August.")
    client.post("/chat", json={"session_id": "fb-session-2", "message": "When do classes start?"})
    mocks.update(hits=[Hit(0.9)])

    q = client.get("/analytics/quality", headers=tokens["couns"]).json()
    week = q["weeks"][0]
    assert week["thumbs_down"] >= 1 and week["low_confidence"] >= 1
    by_q = {i["question"]: i for i in q["items"]}
    assert by_q["CSE fee?"]["rating"] == "down" and by_q["CSE fee?"]["comment"] == "Wanted hostel fee too"
    assert "When do classes start?" in by_q
    assert client.get("/analytics/quality?week=2026-13-45", headers=tokens["couns"]).status_code == 422
    assert client.get("/analytics/quality").status_code == 401


def test_telugu_chat_handoff_and_translation(client, mocks, tokens, monkeypatch):
    import app.chatbot.router as cr

    searched = []
    monkeypatch.setattr(cr, "retrieve", lambda db, q, k=4: searched.append(q) or ([Hit(0.85)] if q == "What is the CSE fee?" else [Hit(0.3)]))
    monkeypatch.setattr(cr, "translate_to_english", lambda t: "What is the CSE fee?")
    mocks["answer"] = "CSE ఫీజు సంవత్సరానికి రూ. 1,00,000."
    r = client.post("/chat", json={"session_id": "te-session-1", "message": "CSE ఫీజు ఎంత?"}).json()
    assert r["handed_off"] is False and r["lang"] == "te" and searched == ["CSE ఫీజు ఎంత?", "What is the CSE fee?"]

    monkeypatch.setattr(cr, "translate_to_english", lambda t: None)
    r = client.post("/chat", json={"session_id": "te-session-1", "message": "మెరైన్ ఇంజనీరింగ్ ఉందా?"}).json()
    assert r["handed_off"] and "కౌన్సెలర్" in r["answer"]
    h = next(x for x in client.get("/handoffs", headers=tokens["couns"]).json() if x["session_id"] == "te-session-1")
    assert h["last_question"] == "మెరైన్ ఇంజనీరింగ్ ఉందా?"
    mocks["answer"] = "Tuition for CSE is Rs. 1,00,000 per year."


# ------------------------------------------------------------------ hand-off assignment + deadline

def test_handoff_assignment_and_overdue(client, mocks, tokens, env):
    a = tokens["admin"]
    users = {u["email"]: u for u in client.get("/admin/users", headers=a).json()["staff"]}
    _seed_staff(env, "cse.couns@t.test", "counsellor")
    _seed_staff(env, "ece.couns@t.test", "counsellor")
    users = {u["email"]: u for u in client.get("/admin/users", headers=a).json()["staff"]}
    cse, ece = users["cse.couns@t.test"]["id"], users["ece.couns@t.test"]["id"]
    assert client.patch(f"/admin/users/{cse}", json={"courses": ["CSE", "cse", " IT ", "<b>"]}, headers=a).status_code == 200
    assert client.patch(f"/admin/users/{ece}", json={"courses": ["ECE"]}, headers=a).status_code == 200
    users = {u["email"]: u for u in client.get("/admin/users", headers=a).json()["staff"]}
    assert users["cse.couns@t.test"]["courses"] == ["CSE", "IT", "b"]
    # the generic counsellor from other tests handles everything; make it ECE-only so CSE routing is clear
    client.patch(f"/admin/users/{users['couns@t.test']['id']}", json={"courses": ["MECH"]}, headers=a)

    mocks.update(hits=[Hit(0.1)])
    client.post("/chat", json={"session_id": "assign-sess-1", "message": "Lateral entry seats?", "course_interest": "CSE"})
    mocks.update(hits=[Hit(0.9)])
    h = next(x for x in client.get("/handoffs", headers=tokens["couns"]).json() if x["session_id"] == "assign-sess-1")
    assert h["assigned_to"] == cse and h["assigned_to_email"] == "cse.couns@t.test" and h["overdue"] is False

    # a visitor who did not say the course is routed once they type it in the contact form
    mocks.update(hits=[Hit(0.1)])
    client.post("/chat", json={"session_id": "assign-sess-2", "message": "Is there a sports quota?"})
    mocks.update(hits=[Hit(0.9)])
    h2 = next(x for x in client.get("/handoffs", headers=tokens["couns"]).json() if x["session_id"] == "assign-sess-2")
    assert h2["assigned_to"] != cse
    client.post("/chat/contact", json={"session_id": "assign-sess-2", "phone": "9876500000", "course_interest": "cse"})
    h2 = next(x for x in client.get("/handoffs", headers=tokens["couns"]).json() if x["session_id"] == "assign-sess-2")
    assert h2["assigned_to"] == cse and h2["course_interest"] == "cse"

    # 25 hours with no reply -> overdue, shown first, counted on the overview
    _sql(env, "UPDATE handoffs SET created_at = now() - interval '25 hours' WHERE id = :i", i=h["id"])
    over = client.get("/handoffs?status=overdue", headers=tokens["couns"]).json()
    assert [x["id"] for x in over] == [h["id"]] and over[0]["age_hours"] >= 25
    assert client.get("/analytics/summary?days=1", headers=tokens["couns"]).json()["totals"]["overdue_handoffs"] >= 1

    cse_tok = _login(client, "/auth/counsellor/login", "cse.couns@t.test").json()["access_token"]
    mine = client.get("/handoffs?mine=true", headers={"Authorization": f"Bearer {cse_tok}"}).json()
    assert [x["id"] for x in mine] == [h["id"], h2["id"]]  # overdue first, then newest

    # re-assign, then a drafted reply stops the clock
    assert client.post(f"/handoffs/{h['id']}/assign", json={"staff_id": ece}, headers=tokens["couns"]).json()["assigned_to"] == ece
    assert client.post(f"/handoffs/{h['id']}/assign", json={"staff_id": 999999}, headers=tokens["couns"]).status_code == 404
    client.post("/messages", json={"enquiry_id": h["enquiry_id"], "body": "We will call you today."}, headers=tokens["couns"])
    assert client.get("/handoffs?status=overdue", headers=tokens["couns"]).json() == []
    assert client.get("/staff-directory", headers=tokens["couns"]).status_code == 200
    assert "password_hash" not in str(client.get("/staff-directory", headers=tokens["couns"]).json())


# ------------------------------------------------------------------ status steps

def test_applicant_status_steps(client, tokens):
    stu = _student(client, "steps@t.test", "Steps Student")
    app_id = client.post("/me/application", json={"full_name": "Steps Student", "course": "CSE"}, headers=stu).json()["id"]
    mine = client.get("/me/application", headers=stu).json()
    assert [s["step"] for s in mine["steps"]] == ["documents", "review", "counselling", "fee"]
    assert mine["current_step"] == "documents" and all(s["status"] == "pending" for s in mine["steps"])

    h = tokens["couns"]
    friday = date.today() + timedelta(days=3)
    r = client.put(f"/applicants/{app_id}/steps/documents", json={"status": "done"}, headers=h)
    assert r.status_code == 200 and r.json()[0]["completed_date"] == date.today().isoformat()
    r = client.put(f"/applicants/{app_id}/steps/counselling", headers=h,
                   json={"status": "pending", "scheduled_date": friday.isoformat(), "note": "Hall B, bring originals"})
    assert r.status_code == 200
    assert client.put(f"/applicants/{app_id}/steps/admitted", json={"status": "done"}, headers=h).status_code == 422
    assert client.put(f"/applicants/{app_id}/steps/fee", json={"status": "approved"}, headers=h).status_code == 422
    assert client.put(f"/applicants/{app_id}/steps/fee", json={"status": "pending"}, headers=stu).status_code == 401
    assert client.put("/applicants/999999/steps/fee", json={"status": "pending"}, headers=h).status_code == 404

    mine = client.get("/me/application", headers=stu).json()
    c = next(s for s in mine["steps"] if s["step"] == "counselling")
    assert c["scheduled_date"] == friday.isoformat() and c["note"] == "Hall B, bring originals"
    assert mine["current_step"] == "review"
    assert "updated_by" not in c


# ------------------------------------------------------------------ documents

def test_duplicates_multipage_pdf_and_staff_values(client, mocks, tokens):
    h = tokens["couns"]
    a1 = client.post("/applicants", json={"full_name": "Dup One"}, headers=h).json()["id"]
    a2 = client.post("/applicants", json={"full_name": "Dup Two"}, headers=h).json()["id"]
    mocks["extracted"] = {"document_type": "tc", "student_name": "Dup One", "subject_marks": []}
    same = png()
    up = lambda aid, data, t="tc", name="x.png", mime="image/png": client.post(  # noqa: E731
        f"/applicants/{aid}/documents", headers=h, data={"doc_type": t}, files={"file": (name, data, mime)})
    assert up(a1, same).status_code == 201
    r = up(a1, same)
    assert r.status_code == 409 and "already uploaded" in r.json()["detail"]
    mocks["extracted"] = {"document_type": "tc", "student_name": "Dup Two", "subject_marks": []}
    r = up(a2, same)
    assert r.status_code == 201 and "DUPLICATE_OTHER_APPLICANT" in {f["code"] for f in r.json()["flags"]}

    # multi-page PDF
    r = up(a1, _pdf(3), "id_proof", "id.pdf", "application/pdf")
    assert r.status_code == 201 and r.json()["page_count"] == 3
    assert up(a1, _pdf(11), "id_proof", "big.pdf", "application/pdf").status_code == 413
    r = up(a1, _pdf(1, password="pw"), "id_proof", "locked.pdf", "application/pdf")
    assert r.status_code == 415 and "password" in r.json()["detail"]

    # staff-entered rank compared after upload, and again when staff fix the value
    mocks["extracted"] = {"document_type": "rank_card", "student_name": "Dup One", "rank": 1200, "subject_marks": []}
    assert not up(a1, png(), "rank_card").json()["flags"]
    r = client.put(f"/applicants/{a1}/staff-values", json={"staff_rank": 1500}, headers=h)
    assert r.status_code == 200 and [f["code"] for f in r.json()["flags"]] == ["RANK_MISMATCH"]
    v = client.get(f"/applicants/{a1}/verification", headers=h).json()
    assert v["applicant"]["staff_rank"] == 1500 and any(f["code"] == "RANK_MISMATCH" for f in v["flags"])
    r = client.put(f"/applicants/{a1}/staff-values", json={"staff_rank": 1200}, headers=h)
    assert r.json()["flags"] == []
    v = client.get(f"/applicants/{a1}/verification", headers=h).json()
    assert not any(f["code"] == "RANK_MISMATCH" for f in v["flags"])  # old pending flag replaced

    # entered BEFORE the memo is uploaded -> checked at upload
    client.put(f"/applicants/{a1}/staff-values", json={"staff_inter_marks": 848}, headers=h)
    mocks["extracted"] = {"document_type": "inter_marks", "student_name": "Dup One", "marks_obtained": 948,
                          "maximum_marks": 1000, "year_of_passing": date.today().year, "subject_marks": []}
    assert "MARKS_DIFFER_FROM_STAFF" in {f["code"] for f in up(a1, png(), "inter_marks").json()["flags"]}
    assert client.put(f"/applicants/{a1}/staff-values", json={"staff_rank": -5}, headers=h).status_code == 422
    assert client.put(f"/applicants/{a1}/staff-values", json={}, headers=h).status_code == 422
    mocks["extracted"] = None


# ------------------------------------------------------------------ reminders + WhatsApp

def test_reminder_drafts_wait_for_approval(client, tokens, env):
    stu = _student(client, "remind@t.test", "Remind Student")
    app_id = client.post("/me/application", json={"full_name": "Remind Student"}, headers=stu).json()["id"]
    soon = date.today() + timedelta(days=2)
    client.put(f"/applicants/{app_id}/steps/counselling", json={"status": "pending", "scheduled_date": soon.isoformat()},
               headers=tokens["couns"])

    r = client.post("/reminders/draft", headers=tokens["couns"])
    assert r.status_code == 201 and r.json()["created"] >= 2
    pend = [m for m in client.get("/messages", headers=tokens["couns"]).json() if m["recipient"] == "Remind Student"]
    kinds = sorted(m["body"].split("\n")[2][:25] for m in pend)
    assert len(pend) == 2 and all(m["status"] == "pending" and m["kind"] == "reminder" for m in pend)
    assert any("5 documents are still missing" in m["body"] for m in pend), kinds
    assert any(f"counselling is on" in m["body"] and f"{soon:%A}" in m["body"] for m in pend)
    assert client.get("/me/notifications", headers=stu).json()["unread"] == 0  # nothing sent

    again = client.post("/reminders/draft", headers=tokens["couns"]).json()
    assert again["skipped_recent"] >= 2
    assert len([m for m in client.get("/messages", headers=tokens["couns"]).json() if m["recipient"] == "Remind Student"]) == 2
    assert client.post("/reminders/draft").status_code == 401


def test_whatsapp_send_after_approval(client, tokens, monkeypatch):
    import app.staff_api as sa
    from app.config import get_settings

    enq = client.post("/enquiries", json={"name": "WA Parent", "phone": "98765 11111", "source": "whatsapp"},
                      headers=tokens["couns"]).json()["id"]
    mid = client.post("/messages", json={"enquiry_id": enq, "channel": "whatsapp", "body": "Counselling is on Friday."},
                      headers=tokens["couns"]).json()["id"]
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).status_code == 409  # still pending
    client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"])

    # WhatsApp switched off and no student account -> clear refusal, message stays approved
    monkeypatch.setenv("WHATSAPP_MODE", "off"); get_settings.cache_clear()
    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 422 and "WhatsApp sending is not set up" in r.json()["detail"]

    monkeypatch.setenv("WHATSAPP_MODE", "cloud"); monkeypatch.setenv("WHATSAPP_TOKEN", "t"); monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1")
    get_settings.cache_clear()
    calls = []
    monkeypatch.setattr(sa, "send_whatsapp", lambda num, body: calls.append((num, body)) or ("sent", "wamid.X"))
    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 200 and r.json()["whatsapp"] == "sent"
    assert calls == [("919876511111", "Counselling is on Friday.")]
    row = next(m for m in client.get("/messages?status=sent", headers=tokens["couns"]).json() if m["id"] == mid)
    assert row["wa_status"] == "sent" and row["to_phone"] == "919876511111"
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).status_code == 409  # never twice
    get_settings.cache_clear()


def test_whatsapp_failure_keeps_message_approved(client, tokens, monkeypatch):
    import app.staff_api as sa
    from app.config import get_settings
    from app.whatsapp import WhatsAppError

    monkeypatch.setenv("WHATSAPP_MODE", "console"); get_settings.cache_clear()
    enq = client.post("/enquiries", json={"name": "WA Two", "phone": "9876522222", "source": "call"}, headers=tokens["couns"]).json()["id"]
    mid = client.post("/messages", json={"enquiry_id": enq, "channel": "whatsapp", "body": "hi"}, headers=tokens["couns"]).json()["id"]
    client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"])

    def boom(*a):
        raise WhatsAppError("131047: Re-engagement message")
    monkeypatch.setattr(sa, "send_whatsapp", boom)
    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 502
    row = next(m for m in client.get("/messages?status=approved", headers=tokens["couns"]).json() if m["id"] == mid)
    assert row["wa_status"] == "failed" and "131047" in row["send_error"]
    get_settings.cache_clear()


# ------------------------------------------------------------------ analytics

def test_funnel_unanswered_and_csv(client, mocks, tokens, env):
    h = tokens["couns"]
    _sql(env, "DELETE FROM enquiries")
    for st in ("new", "new", "applied", "admitted"):
        client.post("/enquiries", json={"status": st, "source": "walk_in", "region": "Guntur"}, headers=h)
    client.post("/enquiries", json={"status": "new", "name": "=HYPERLINK(\"http://evil\")", "source": "call"}, headers=h)

    mocks.update(hits=[Hit(0.1)])
    for sess, q in [("un-1x-sess", "Do you offer Marine Engineering?"), ("un-2x-sess", "do you offer marine engineering"),
                    ("un-3x-sess", "Is there a bus from Anakapalle?")]:
        client.post("/chat", json={"session_id": sess, "message": q})
    client.post("/chat", json={"session_id": "un-4x-sess", "message": "I want to talk to a counsellor"})  # not 'unanswered'
    mocks.update(hits=[Hit(0.9)])

    s = client.get("/analytics/summary?days=30", headers=h).json()
    f = {x["stage"]: x for x in s["conversion_funnel"]}
    assert f["enquiry"]["n"] >= 5 and f["applied"]["n"] == 2 and f["admitted"]["n"] == 1
    assert f["admitted"]["pct_of_previous"] == 50.0
    top = s["unanswered"][0]
    assert top["count"] == 2 and "marine" in top["question"].lower()
    assert all("counsellor" not in u["question"] for u in s["unanswered"])

    r = client.get("/analytics/export.csv?kind=summary&days=30", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert "funnel,Applied,2" in r.text and "HYPERLINK" not in r.text  # aggregates only

    assert client.get("/analytics/export.csv?kind=enquiries", headers=h).status_code == 403
    r = client.get("/analytics/export.csv?kind=enquiries", headers=tokens["admin"])
    assert r.status_code == 200 and "'=HYPERLINK" in r.text
    assert any(x["action"] == "export_enquiries_csv" for x in client.get("/admin/audit", headers=tokens["admin"]).json())
    assert client.get("/analytics/export.csv?kind=secrets", headers=tokens["admin"]).status_code == 422
    assert client.get("/analytics/export.csv").status_code == 401


# ------------------------------------------------------------------ staff FAQ entries

def test_staff_faq_entries(client, mocks, tokens):
    a = tokens["admin"]
    r = client.post("/admin/kb/entries", json={"question": "Is there a bus from Anakapalle?",
                                               "answer": "Yes, college buses run from Anakapalle (sample)."}, headers=a)
    assert r.status_code == 201 and r.json()["source"] == "staff_faq_entries.md"
    assert any(k["source"] == "staff_faq_entries.md" for k in client.get("/admin/kb", headers=a).json())
    assert client.post("/admin/kb/entries", json={"question": "Bus?", "answer": "Yes"}, headers=a).status_code == 422
    assert client.post("/admin/kb/entries", json={"question": "Is there a bus?", "answer": "Yes, there is."},
                       headers=tokens["couns"]).status_code == 403
    entries = client.get("/admin/kb/entries", headers=a).json()
    assert entries[0]["created_by_email"] == "admin@t.test"
    assert client.delete(f"/admin/kb/entries/{entries[0]['id']}", headers=a).status_code == 200
    assert not any(k["source"] == "staff_faq_entries.md" for k in client.get("/admin/kb", headers=a).json())
    assert client.delete(f"/admin/kb/entries/{entries[0]['id']}", headers=a).status_code == 404


# ------------------------------------------------------------------ Supabase Storage backend

def test_documents_stored_in_supabase_bucket(client, mocks, tokens, monkeypatch):
    import app.storage as st
    from app.config import get_settings

    bucket: dict[str, bytes] = {}

    class R:
        def __init__(self, status, content=b""):
            self.status_code, self.content, self.text = status, content, ""

    def post(url, data=None, timeout=None, headers=None, json=None):
        bucket[url.rsplit("/", 1)[1]] = data
        return R(200)

    def get(url, headers=None, timeout=None):
        name = url.rsplit("/", 1)[1]
        return R(200, bucket[name]) if name in bucket else R(404)

    monkeypatch.setattr(st.requests, "post", post)
    monkeypatch.setattr(st.requests, "get", get)
    monkeypatch.setenv("STORAGE_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "sb_secret_test")
    get_settings.cache_clear()
    try:
        stu = _student(client, "bucket@t.test", "Bucket Student")
        client.post("/me/application", json={"full_name": "Bucket Student"}, headers=stu)
        mocks["extracted"] = {"document_type": "tc", "student_name": "Bucket Student", "subject_marks": []}
        data = png()
        r = client.post("/me/application/documents", data={"doc_type": "tc"}, files={"file": ("t.png", data, "image/png")}, headers=stu)
        assert r.status_code == 201 and len(bucket) == 1
        doc_id = r.json()["document_id"]
        # owner and staff get the file back from the bucket; nobody else
        got = client.get(f"/me/application/documents/{doc_id}/file", headers=stu)
        assert got.status_code == 200 and got.content == data and got.headers["content-type"] == "image/png"
        assert client.get(f"/documents/{doc_id}/file", headers=tokens["couns"]).content == data
        assert client.get(f"/me/application/documents/{doc_id}/file", headers=_student(client, "bucket2@t.test", "Other")).status_code == 404
        assert client.get(f"/documents/{doc_id}/file").status_code == 401
        # file deleted from the bucket -> clear 404; bucket down -> 503 on upload
        bucket.clear()
        assert "upload it again" in client.get(f"/documents/{doc_id}/file", headers=tokens["couns"]).json()["detail"]
        monkeypatch.setattr(st.requests, "post", lambda *a, **k: R(500))
        r = client.post("/me/application/documents", data={"doc_type": "id_proof"}, files={"file": ("i.png", png(), "image/png")}, headers=stu)
        assert r.status_code == 503
    finally:
        mocks["extracted"] = None
        get_settings.cache_clear()
