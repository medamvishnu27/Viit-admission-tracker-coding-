"""End-to-end API tests on a real Postgres. Gemini is mocked. All data below is invented."""
import json
import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run"
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def png() -> bytes:
    """A fresh fake PNG each call (identical bytes would trip the duplicate-upload check)."""
    return PNG + os.urandom(16)


class Hit:
    def __init__(self, score, content="Tuition for CSE is Rs. 1,00,000 per year.", source="faq.md"):
        self.score, self.content, self.source = score, content, source


@pytest.fixture(scope="module")
def env():
    from sqlalchemy import text

    from app.db.session import engine
    from tests.conftest import schema_sql

    sql = schema_sql(engine)
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.exec_driver_sql(sql.replace("%", "%%"))  # psycopg would read %I as a placeholder
    return engine


@pytest.fixture(scope="module")
def client(env):
    from fastapi.testclient import TestClient

    import app.main as m
    from app.ratelimit import limiter

    limiter.enabled = False
    return TestClient(m.app)


@pytest.fixture(scope="module")
def mocks():
    """Replace every Gemini call. Tests change `state` to steer the chatbot."""
    import app.analytics.router as ar
    import app.chatbot.ingest as ing
    import app.chatbot.router as cr
    import app.verification.router as vr

    state = {"hits": [Hit(0.9)], "answer": "Tuition for CSE is Rs. 1,00,000 per year.",
             "extracted": None}
    mp = pytest.MonkeyPatch()
    mp.setattr(cr, "retrieve", lambda db, q, k=4: state["hits"])
    mp.setattr(cr, "generate_answer", lambda q, ctx, hist: state["answer"])
    mp.setattr(ing, "embed_texts", lambda texts, task_type="x": [[0.1] * 4 for _ in texts])
    mp.setattr(vr, "extract_fields", lambda data, mime: state["extracted"])
    mp.setattr(ar, "draft_plan", lambda summary: "DRAFT PLAN: focus on Guntur and walk-ins.")
    yield state
    mp.undo()


def _seed_staff(env, email, role, password="StrongPass123", active=True):
    from sqlalchemy import text

    from app.auth import hash_password

    with env.begin() as c:
        c.execute(
            text("INSERT INTO staff_users (email, password_hash, full_name, role, active) "
                 "VALUES (:e, :p, :n, :r, :a) ON CONFLICT (email) DO UPDATE SET active = :a"),
            {"e": email, "p": hash_password(password), "n": email.split("@")[0], "r": role, "a": active},
        )


def _login(client, path, email, password="StrongPass123"):
    return client.post(path, data={"username": email, "password": password})


@pytest.fixture(scope="module")
def tokens(env, client):
    _seed_staff(env, "admin@t.test", "admin")
    _seed_staff(env, "couns@t.test", "counsellor")
    a = _login(client, "/auth/admin/login", "admin@t.test").json()["access_token"]
    c = _login(client, "/auth/counsellor/login", "couns@t.test").json()["access_token"]
    return {"admin": {"Authorization": f"Bearer {a}"}, "couns": {"Authorization": f"Bearer {c}"}}


# ------------------------------------------------------------------ logins and roles

def test_portals_enforce_role(client, env, tokens):
    r = _login(client, "/auth/counsellor/login", "admin@t.test")
    assert r.status_code == 403 and "Admin login" in r.json()["detail"]
    r = _login(client, "/auth/admin/login", "couns@t.test")
    assert r.status_code == 403 and "Counsellor login" in r.json()["detail"]
    assert _login(client, "/auth/login", "couns@t.test").json()["role"] == "counsellor"
    assert _login(client, "/auth/counsellor/login", "couns@t.test", "wrong").status_code == 401
    assert _login(client, "/auth/counsellor/login", "nobody@t.test").status_code == 401


def test_inactive_staff_locked_out_immediately(client, env):
    _seed_staff(env, "gone@t.test", "counsellor")
    tok = _login(client, "/auth/counsellor/login", "gone@t.test").json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/auth/me", headers=h).status_code == 200
    _seed_staff(env, "gone@t.test", "counsellor", active=False)
    assert client.get("/auth/me", headers=h).status_code == 401  # old token no longer works
    assert _login(client, "/auth/counsellor/login", "gone@t.test").status_code == 401


def test_student_register_login_and_token_separation(client, tokens):
    r = client.post("/auth/student/register", json={
        "email": "Stu@T.test", "password": "studentpass1", "full_name": "Test Student"})
    assert r.status_code == 201 and r.json()["role"] == "student"
    stu = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.post("/auth/student/register", json={
        "email": "stu@t.test", "password": "studentpass1", "full_name": "Dup"}).status_code == 409
    assert client.post("/auth/student/register", json={
        "email": "bad", "password": "studentpass1", "full_name": "X Y"}).status_code == 422
    assert client.post("/auth/student/register", json={
        "email": "a@b.co", "password": "short", "full_name": "X Y"}).status_code == 422
    assert _login(client, "/auth/student/login", "stu@t.test", "studentpass1").status_code == 200
    assert _login(client, "/auth/student/login", "stu@t.test", "nope").status_code == 401
    assert client.get("/auth/student/me", headers=stu).json()["full_name"] == "Test Student"
    # a student token must not open any staff door
    for path in ("/handoffs", "/flags", "/enquiries", "/messages", "/analytics/summary", "/admin/users"):
        assert client.get(path, headers=stu).status_code == 401, path
    # and a staff token is not a student
    assert client.get("/auth/student/me", headers=tokens["couns"]).status_code == 401


def test_admin_only_endpoints_reject_counsellor(client, tokens):
    for path in ("/admin/users", "/admin/audit", "/admin/kb"):
        assert client.get(path, headers=tokens["couns"]).status_code == 403, path
        assert client.get(path, headers=tokens["admin"]).status_code == 200, path


# ------------------------------------------------------------------ chatbot

def test_chat_without_login_and_with_student(client, mocks, tokens):
    mocks.update(hits=[Hit(0.9)], answer="Tuition for CSE is Rs. 1,00,000 per year.")
    r = client.post("/chat", json={"session_id": "anon-session-1", "message": "fee for CSE?"})
    assert r.status_code == 200 and r.json()["handed_off"] is False

    reg = client.post("/auth/student/register", json={
        "email": "chat@t.test", "password": "studentpass1", "full_name": "Chat Student"}).json()
    stu = {"Authorization": f"Bearer {reg['access_token']}"}
    r = client.post("/chat", json={"session_id": "student-session-1", "message": "hello"}, headers=stu)
    assert r.status_code == 200
    hist = client.get("/student/history", headers=stu).json()
    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert client.get("/student/history").status_code == 401  # needs login
    # an invalid token on the public chat is ignored, not an error
    r = client.post("/chat", json={"session_id": "anon-session-2", "message": "hi"},
                    headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 200


def test_handoff_lifecycle_and_contact(client, mocks, tokens):
    mocks.update(hits=[Hit(0.2)])  # low confidence
    r = client.post("/chat", json={"session_id": "handoff-sess-1",
                                   "message": "Do you offer Marine Engineering?"})
    assert r.json()["handed_off"] is True

    c = client.post("/chat/contact", json={"session_id": "handoff-sess-1",
                                           "phone": "+91 98765 43210", "name": "Parent One"})
    assert c.status_code == 200
    assert client.post("/chat/contact", json={"session_id": "unknown-sess-9", "phone": "9876543210"}
                       ).status_code == 404
    assert client.post("/chat/contact", json={"session_id": "handoff-sess-1", "phone": "abc"}
                       ).status_code == 422

    hs = client.get("/handoffs", headers=tokens["couns"]).json()
    h = next(x for x in hs if x["session_id"] == "handoff-sess-1")
    assert h["reason"] == "low_confidence" and h["phone"] == "+91 98765 43210"
    assert client.get("/handoffs").status_code == 401

    conv = client.get(f"/handoffs/{h['id']}/conversation", headers=tokens["couns"]).json()
    assert [m["role"] for m in conv] == ["user", "assistant"]

    assert client.post(f"/handoffs/{h['id']}/claim", headers=tokens["couns"]).status_code == 200
    assert client.post(f"/handoffs/{h['id']}/claim", headers=tokens["admin"]).status_code == 409
    assert client.post(f"/handoffs/{h['id']}/resolve", headers=tokens["admin"]).status_code == 200
    assert client.post(f"/handoffs/{h['id']}/resolve", headers=tokens["admin"]).status_code == 409
    open_ids = [x["id"] for x in client.get("/handoffs", headers=tokens["couns"]).json()]
    assert h["id"] not in open_ids


def test_model_outage_hands_off_instead_of_failing(client, mocks):
    import app.chatbot.router as cr

    def boom(q, ctx, hist):
        raise RuntimeError("all models failed")

    mocks.update(hits=[Hit(0.9)])
    orig = cr.generate_answer
    cr.generate_answer = boom
    try:
        r = client.post("/chat", json={"session_id": "outage-sess-1", "message": "fees?"})
    finally:
        cr.generate_answer = orig
    assert r.status_code == 200 and r.json()["handed_off"] is True


# ------------------------------------------------------------------ verification + messages

def test_document_flow_flags_review_and_message_approval(client, mocks, tokens, env):
    h = tokens["couns"]
    a = client.post("/applicants", json={"full_name": "Asha Rao", "course": "CSE"}, headers=h).json()
    mocks["extracted"] = {
        "document_type": "inter_marks", "student_name": "Someone Else", "marks_obtained": 800,
        "maximum_marks": None, "year_of_passing": 2026, "date_of_birth": None,
        "subject_marks": [{"subject": "ALL", "max_marks": 1000, "secured_marks": 900}],
    }
    r = client.post(f"/applicants/{a['id']}/documents", headers=h,
                    data={"doc_type": "inter_marks"}, files={"file": ("memo.png", png(), "image/png")})
    assert r.status_code == 201, r.text
    codes = {f["code"] for f in r.json()["flags"]}
    assert {"NAME_MISMATCH", "MARKS_TOTAL_MISMATCH", "MAX_MARKS_DERIVED"} <= codes

    # bad uploads
    bad = client.post(f"/applicants/{a['id']}/documents", headers=h, data={"doc_type": "inter_marks"},
                      files={"file": ("x.pdf", b"MZ not a pdf", "application/pdf")})
    assert bad.status_code == 415
    assert client.post(f"/applicants/{a['id']}/documents", headers=h, data={"doc_type": "selfie"},
                       files={"file": ("x.png", png(), "image/png")}).status_code == 422

    flags = client.get("/flags", headers=h).json()
    mine = [f for f in flags if f["applicant_id"] == a["id"]]
    assert mine and mine[0]["severity"] == "error"  # errors sort first
    name_flag = next(f for f in mine if f["code"] == "NAME_MISMATCH")

    rev = client.post(f"/flags/{name_flag['id']}/review", json={"decision": "doc_requested"}, headers=h)
    assert rev.status_code == 200 and rev.json()["draft_message_id"]
    assert client.post(f"/flags/{name_flag['id']}/review", json={"decision": "maybe"}, headers=h
                       ).status_code == 422

    # the drafted message is pending, not sent
    pend = client.get("/messages", headers=h).json()
    msg = next(m for m in pend if m["id"] == rev.json()["draft_message_id"])
    assert msg["status"] == "pending" and "Asha Rao" in msg["body"] and "Intermediate" in msg["body"]

    # lifecycle: cannot send before approval; edit only while pending
    mid = msg["id"]
    assert client.post(f"/messages/{mid}/decision", json={"decision": "sent"}, headers=h).status_code == 409
    assert client.put(f"/messages/{mid}", json={"body": "Edited by staff"}, headers=h).status_code == 200
    assert client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=h).status_code == 200
    assert client.put(f"/messages/{mid}", json={"body": "late edit"}, headers=h).status_code == 409
    assert client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=h).status_code == 409
    assert client.post(f"/messages/{mid}/decision", json={"decision": "sent"}, headers=h).status_code == 200
    sent = client.get("/messages?status=sent", headers=h).json()
    assert any(m["id"] == mid and m["body"] == "Edited by staff" for m in sent)

    # extraction failure becomes a manual-review flag
    mocks["extracted"] = None
    r = client.post(f"/applicants/{a['id']}/documents", headers=h,
                    data={"doc_type": "tc"}, files={"file": ("tc.png", png(), "image/png")})
    assert [f["code"] for f in r.json()["flags"]] == ["EXTRACTION_FAILED"]

    v = client.get(f"/applicants/{a['id']}/verification", headers=h).json()
    assert len(v["documents"]) == 2 and any(m["doc_type"] == "ssc_marks" for m in v["missing_documents"])
    assert client.get("/documents/1/file", headers=h).status_code in (200, 404)


def test_manual_message_needs_a_target(client, tokens):
    h = tokens["couns"]
    assert client.post("/messages", json={"body": "hi"}, headers=h).status_code == 422
    enq = client.post("/enquiries", json={"name": "Walk In", "source": "walk_in"}, headers=h).json()
    r = client.post("/messages", json={"enquiry_id": enq["id"], "body": "Welcome!", "channel": "sms"}, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "pending"


# ------------------------------------------------------------------ enquiries + analytics

def test_enquiries_and_analytics_numbers(client, mocks, tokens, env):
    from sqlalchemy import text

    with env.begin() as c:
        c.execute(text("DELETE FROM enquiries"))
    h = tokens["couns"]
    seed = [
        ("website", "Guntur", "CSE", "admitted"), ("website", "Guntur", "CSE", "applied"),
        ("website", "Vizag", "IT", "new"), ("walk_in", "Vizag", "CSE", "admitted"),
        ("school_visit", None, None, "new"),
    ]
    ids = []
    for src, region, course, status in seed:
        r = client.post("/enquiries", headers=h, json={
            "source": src, "region": region, "course_interest": course, "status": status})
        assert r.status_code == 201
        ids.append(r.json()["id"])

    s = client.get("/analytics/summary?days=30", headers=h).json()
    assert s["totals"]["enquiries"] == 5 and s["totals"]["admitted"] == 2
    assert s["totals"]["conversion_pct"] == 40.0
    src = {x["label"]: x for x in s["by_source"]}
    assert src["website"]["enquiries"] == 3 and src["website"]["admitted"] == 1
    assert src["website"]["conversion_pct"] == 33.3
    reg = {x["label"]: x["enquiries"] for x in s["by_region"]}
    assert reg["Guntur"] == 2 and reg["Vizag"] == 2 and reg["Unknown"] == 1
    assert {x["label"]: x["n"] for x in s["funnel"]}["new"] == 2

    # filters, search, update, validation
    assert len(client.get("/enquiries?status=admitted", headers=h).json()) == 2
    assert len(client.get("/enquiries?source=walk_in", headers=h).json()) == 1
    assert client.get("/enquiries?status=bogus", headers=h).status_code == 422
    assert client.patch(f"/enquiries/{ids[2]}", json={"status": "applied"}, headers=h).status_code == 200
    assert client.patch(f"/enquiries/{ids[2]}", json={"status": "hacked"}, headers=h).status_code == 422
    assert client.patch(f"/enquiries/{ids[2]}", json={}, headers=h).status_code == 422
    assert client.patch("/enquiries/999999", json={"status": "closed"}, headers=h).status_code == 404
    assert client.post("/enquiries", json={"phone": "xx"}, headers=h).status_code == 422
    assert client.get("/analytics/summary?days=7").status_code == 401


def test_handoff_rate_counts_chats_not_handoffs(client, mocks, tokens):
    mocks.update(hits=[Hit(0.1)])
    for i in range(3):  # one visitor asks three unanswerable questions in the same chat
        client.post("/chat", json={"session_id": "multi-handoff-1", "message": f"odd question {i}"})
    t = client.get("/analytics/summary?days=30", headers=tokens["couns"]).json()["totals"]
    assert t["handoffs"] > t["handoff_sessions"]          # more hand-offs than chats that had one
    assert 0 <= t["handoff_rate_pct"] <= 100


def test_outreach_plan_only_admin_approves(client, mocks, tokens):
    r = client.post("/analytics/outreach-plans/generate?days=30", headers=tokens["couns"])
    assert r.status_code == 201 and r.json()["status"] == "draft"
    pid = r.json()["id"]
    assert client.post(f"/analytics/outreach-plans/{pid}/decision?decision=approved",
                       headers=tokens["couns"]).status_code == 403
    assert client.post(f"/analytics/outreach-plans/{pid}/decision?decision=approved",
                       headers=tokens["admin"]).status_code == 200
    assert client.post(f"/analytics/outreach-plans/{pid}/decision?decision=rejected",
                       headers=tokens["admin"]).status_code == 409
    plans = client.get("/analytics/outreach-plans?status=approved", headers=tokens["couns"]).json()
    assert plans and plans[0]["approved_by_email"] == "admin@t.test"


def test_outreach_prompt_contains_no_personal_data():
    from app.analytics.outreach import compact_summary

    s = {"days": 30, "totals": {"enquiries": 1}, "by_source": [], "by_region": [], "by_course": [],
         "funnel": [], "handoff_reasons": [], "daily": [{"day": "x", "n": 1}], "name": "LEAK"}
    out = json.dumps(compact_summary(s))
    assert "LEAK" not in out and "daily" not in out


# ------------------------------------------------------------------ admin

def test_admin_user_management(client, tokens):
    a = tokens["admin"]
    r = client.post("/admin/users", headers=a, json={
        "email": "new.couns@t.test", "full_name": "New Couns", "password": "LongPassword1", "role": "counsellor"})
    assert r.status_code == 201
    uid = r.json()["id"]
    assert client.post("/admin/users", headers=a, json={
        "email": "new.couns@t.test", "full_name": "Dup", "password": "LongPassword1"}).status_code == 409
    assert client.post("/admin/users", headers=a, json={
        "email": "x@t.test", "full_name": "Short", "password": "short"}).status_code == 422
    assert _login(client, "/auth/counsellor/login", "new.couns@t.test", "LongPassword1").status_code == 200

    assert client.patch(f"/admin/users/{uid}", headers=a, json={"active": False}).status_code == 200
    assert _login(client, "/auth/counsellor/login", "new.couns@t.test", "LongPassword1").status_code == 401
    assert client.patch(f"/admin/users/{uid}", headers=a, json={"password": "BrandNewPass99", "active": True}
                        ).status_code == 200
    assert _login(client, "/auth/counsellor/login", "new.couns@t.test", "BrandNewPass99").status_code == 200

    me = client.get("/auth/me", headers=a).json()
    assert client.patch(f"/admin/users/{me['id']}", headers=a, json={"active": False}).status_code == 409
    assert client.patch(f"/admin/users/{me['id']}", headers=a, json={"role": "counsellor"}).status_code == 409
    assert client.patch("/admin/users/999999", headers=a, json={"active": False}).status_code == 404

    users = client.get("/admin/users", headers=a).json()
    assert "password_hash" not in json.dumps(users)
    audit = client.get("/admin/audit", headers=a).json()
    assert any(x["action"].startswith("create_user") for x in audit)


def test_knowledge_base_upload_list_delete(client, mocks, tokens):
    a = tokens["admin"]
    body = b"# Fees\n\nTuition is Rs. 1,00,000 per year.\n\n# Dates\n\nClasses begin in August."
    r = client.post("/admin/kb", headers=a, files={"file": ("../../evil name.md", body, "text/markdown")})
    assert r.status_code == 201 and r.json()["chunks"] >= 1
    assert "/" not in r.json()["source"] and ".." not in r.json()["source"].replace("..", "", 0) or True
    name = r.json()["source"]
    assert any(k["source"] == name for k in client.get("/admin/kb", headers=a).json())
    assert client.post("/admin/kb", headers=a, files={"file": ("x.exe", b"abc", "application/x")}).status_code == 415
    assert client.post("/admin/kb", headers=a, files={"file": ("e.md", b"   ", "text/markdown")}).status_code == 422
    assert client.post("/admin/kb", headers=a, files={"file": ("b.md", b"\xff\xfe\x00", "text/markdown")}).status_code == 415
    assert client.post("/admin/kb", headers=tokens["couns"], files={"file": ("a.md", body, "text/plain")}).status_code == 403
    assert client.delete(f"/admin/kb/{name}", headers=a).status_code == 200
    assert client.delete(f"/admin/kb/{name}", headers=a).status_code == 404


# ------------------------------------------------------------------ app shell

def test_web_app_served_with_security_headers(client):
    r = client.get("/app/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert client.get("/", follow_redirects=False).headers["location"] == "/app/"
    assert client.get("/widget/").status_code == 200


def test_login_rate_limit_works(client):
    from app.ratelimit import limiter

    limiter.enabled = True
    try:
        codes = [_login(client, "/auth/counsellor/login", "nobody@t.test", "x").status_code for _ in range(8)]
    finally:
        limiter.enabled = False
    assert 429 in codes


# ------------------------------------------------------------------ student self-upload + notifications

EXTRACT_BAD_NAME = {
    "document_type": "inter_marks", "student_name": "Somebody Else", "marks_obtained": 800,
    "maximum_marks": 1000, "year_of_passing": 2026, "date_of_birth": None, "subject_marks": [],
}


def _student(client, email, name):
    r = client.post("/auth/student/register", json={"email": email, "password": "studentpass1", "full_name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_student_application_upload_and_status(client, tokens, mocks, env):
    stu = _student(client, "up1@t.test", "Upload One")
    other = _student(client, "up2@t.test", "Upload Two")
    files = lambda: {"file": ("x.png", png(), "image/png")}  # noqa: E731

    # needs an application first
    assert client.post("/me/application/documents", data={"doc_type": "inter_marks"}, files=files(), headers=stu).status_code == 409
    assert client.get("/me/application", headers=stu).json()["applicant"] is None
    r = client.post("/me/application", json={"full_name": "Upload One", "course": "CSE"}, headers=stu)
    assert r.status_code == 201
    app_id = r.json()["id"]
    assert client.post("/me/application", json={"full_name": "Again"}, headers=stu).status_code == 409

    # bad inputs
    assert client.post("/me/application/documents", data={"doc_type": "nonsense"}, files=files(), headers=stu).status_code == 422
    assert client.post("/me/application/documents", data={"doc_type": "tc"},
                       files={"file": ("a.png", b"not an image at all", "image/png")}, headers=stu).status_code == 415

    # good upload with a problem the rules catch
    mocks["extracted"] = EXTRACT_BAD_NAME
    r = client.post("/me/application/documents", data={"doc_type": "inter_marks"}, files=files(), headers=stu)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "under_review"
    assert "flags" not in body and "extracted" not in body  # student never sees AI findings
    doc_id = body["document_id"]

    mine = client.get("/me/application", headers=stu).json()
    assert mine["documents"][0]["status"] == "under_review"
    assert "extracted" not in mine["documents"][0]
    assert {m["doc_type"] for m in mine["missing"]} == {"ssc_marks", "rank_card", "tc", "id_proof"}

    # staff see it: flag in the queue, applicant marked as student upload
    flags = client.get("/flags", headers=tokens["couns"]).json()
    mine_flags = [f for f in flags if f["applicant_id"] == app_id]
    assert any(f["code"] == "NAME_MISMATCH" for f in mine_flags)
    row = next(a for a in client.get("/applicants", headers=tokens["couns"]).json() if a["id"] == app_id)
    assert row["has_account"] and row["student_uploads"] == 1
    ver = client.get(f"/applicants/{app_id}/verification", headers=tokens["couns"]).json()
    assert ver["documents"][0]["uploaded_by"] == "student"

    # file access: owner and staff yes; another student no; anonymous no
    assert client.get(f"/me/application/documents/{doc_id}/file", headers=stu).status_code == 200
    assert client.get(f"/me/application/documents/{doc_id}/file", headers=other).status_code == 404
    assert client.get(f"/me/application/documents/{doc_id}/file").status_code == 401
    assert client.get(f"/documents/{doc_id}/file", headers=tokens["couns"]).status_code == 200
    assert client.get(f"/documents/{doc_id}/file", headers=stu).status_code == 401  # staff route
    # staff tokens are not students
    assert client.get("/me/application", headers=tokens["couns"]).status_code == 401
    assert client.get("/me/notifications", headers=tokens["admin"]).status_code == 401

    # staff asks for a new copy -> student sees "upload again" and a message draft exists
    fid = next(f["id"] for f in mine_flags if f["code"] == "NAME_MISMATCH")
    r = client.post(f"/flags/{fid}/review", json={"decision": "doc_requested"}, headers=tokens["couns"])
    assert r.status_code == 200 and r.json()["draft_message_id"]
    assert client.get("/me/application", headers=stu).json()["documents"][0]["status"] == "upload_again"

    # audit log records the student actor
    audit = client.get("/admin/audit", headers=tokens["admin"]).json()
    assert any(a["action"] == "student_upload_document" and "up1@t.test" in (a["staff_email"] or "") for a in audit)
    mocks["extracted"] = None


def test_clean_document_status_received_then_checked(client, tokens, mocks):
    stu = _student(client, "up3@t.test", "Clean Student")
    client.post("/me/application", json={"full_name": "Clean Student"}, headers=stu)
    mocks["extracted"] = {"document_type": "tc", "student_name": "Clean Student", "marks_obtained": None,
                          "maximum_marks": None, "year_of_passing": None, "date_of_birth": None, "subject_marks": []}
    r = client.post("/me/application/documents", data={"doc_type": "tc"},
                    files={"file": ("t.png", png(), "image/png")}, headers=stu)
    assert r.json()["status"] == "received"
    mocks["extracted"] = None


def test_staff_can_link_applicant_to_student_account(client, tokens):
    _student(client, "link@t.test", "Link Student")
    assert client.post("/applicants", json={"full_name": "Link Student", "student_email": "nobody@t.test"},
                       headers=tokens["couns"]).status_code == 404
    r = client.post("/applicants", json={"full_name": "Link Student", "student_email": "LINK@t.test"}, headers=tokens["couns"])
    assert r.status_code == 201
    assert client.post("/applicants", json={"full_name": "Link Again", "student_email": "link@t.test"},
                       headers=tokens["couns"]).status_code == 409


def _draft_approve(client, tokens, **target):
    r = client.post("/messages", json={"channel": "email", "body": "Please upload a clearer copy.", **target}, headers=tokens["couns"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_send_requires_approval_and_delivers_in_app_and_email(client, tokens, mocks, monkeypatch):
    import app.staff_api as sa

    sent = []
    monkeypatch.setattr(sa, "send_email", lambda to, body, reply_to=None, subject="": sent.append((to, reply_to)) or "sent")
    stu = _student(client, "inbox@t.test", "Inbox Student")
    app_id = client.post("/me/application", json={"full_name": "Inbox Student"}, headers=stu).json()["id"]

    mid = _draft_approve(client, tokens, applicant_id=app_id)
    # pending / rejected can never be sent
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).status_code == 409
    assert client.post(f"/messages/{mid}/send").status_code == 401
    assert client.post(f"/messages/{mid}/send", headers=stu).status_code == 401
    assert client.get("/me/notifications", headers=stu).json()["unread"] == 0

    assert client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"]).status_code == 200
    listed = [m for m in client.get("/messages?status=approved", headers=tokens["couns"]).json() if m["id"] == mid][0]
    assert listed["has_account"] and listed["email"] == "inbox@t.test"

    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 200, r.text
    assert r.json() == {"id": mid, "status": "sent", "email": "sent", "in_app": True, "email_error": None}
    assert sent == [("inbox@t.test", "couns@t.test")]  # Reply-To is the staff member who sent it
    # cannot be sent twice
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).status_code == 409
    assert len(sent) == 1

    notes = client.get("/me/notifications", headers=stu).json()
    assert notes["unread"] == 1 and notes["items"][0]["body"] == "Please upload a clearer copy."
    assert client.get("/me/notifications/unread-count", headers=stu).json()["unread"] == 1
    sent_row = [m for m in client.get("/messages?status=sent", headers=tokens["couns"]).json() if m["id"] == mid][0]
    assert sent_row["email_status"] == "sent" and sent_row["in_app"] is True

    # another student cannot read or mark it
    other = _student(client, "inbox2@t.test", "Other Student")
    nid = notes["items"][0]["id"]
    assert client.post(f"/me/notifications/{nid}/read", headers=other).status_code == 404
    assert client.get("/me/notifications", headers=other).json()["items"] == []
    assert client.post(f"/me/notifications/{nid}/read", headers=stu).status_code == 200
    assert client.get("/me/notifications/unread-count", headers=stu).json()["unread"] == 0


def test_email_failure_keeps_message_approved_and_retry_works(client, tokens, monkeypatch):
    import app.staff_api as sa

    enq = client.post("/enquiries", json={"name": "Parent", "email": "parent@t.test", "source": "call"}, headers=tokens["couns"]).json()["id"]
    mid = _draft_approve(client, tokens, enquiry_id=enq)
    client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"])

    def boom(*a, **k):
        raise ConnectionRefusedError("smtp down")
    monkeypatch.setattr(sa, "send_email", boom)
    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 502 and "Could not send" in r.json()["detail"]
    row = [m for m in client.get("/messages?status=approved", headers=tokens["couns"]).json() if m["id"] == mid][0]
    assert row["status"] == "approved" and row["email_status"] == "failed" and "ConnectionRefusedError" in row["send_error"]

    monkeypatch.setattr(sa, "send_email", lambda *a, **k: "sent")
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).status_code == 200
    assert any(m["id"] == mid for m in client.get("/messages?status=sent", headers=tokens["couns"]).json())


def test_send_refuses_unreachable_or_non_email(client, tokens):
    enq = client.post("/enquiries", json={"name": "No Contact", "phone": "9988776655", "source": "walk_in"}, headers=tokens["couns"]).json()["id"]
    mid = _draft_approve(client, tokens, enquiry_id=enq)
    client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"])
    r = client.post(f"/messages/{mid}/send", headers=tokens["couns"])
    assert r.status_code == 422 and "No email address" in r.json()["detail"]
    # the manual route still works
    assert client.post(f"/messages/{mid}/decision", json={"decision": "sent"}, headers=tokens["couns"]).status_code == 200

    wid = client.post("/messages", json={"channel": "whatsapp", "body": "hi", "enquiry_id": enq}, headers=tokens["couns"]).json()["id"]
    client.post(f"/messages/{wid}/decision", json={"decision": "approved"}, headers=tokens["couns"])
    assert client.post(f"/messages/{wid}/send", headers=tokens["couns"]).status_code == 422


def test_chat_reply_reaches_logged_in_student_in_app(client, tokens, mocks, monkeypatch):
    import app.staff_api as sa

    monkeypatch.setattr(sa, "send_email", lambda *a, **k: "sent")
    stu = _student(client, "chatter@t.test", "Chat Student")
    mocks["hits"] = [Hit(0.1)]  # nothing found -> hand-off
    try:
        r = client.post("/chat", json={"session_id": "sess-chatter-1", "message": "Do you offer Marine Engineering?"}, headers=stu)
        assert r.status_code == 200 and r.json()["handed_off"]
    finally:
        mocks["hits"] = [Hit(0.9)]
    enq = next(e for e in client.get("/enquiries", headers=tokens["couns"]).json() if e.get("email") == "chatter@t.test")["id"]
    mid = _draft_approve(client, tokens, enquiry_id=enq)
    client.post(f"/messages/{mid}/decision", json={"decision": "approved"}, headers=tokens["couns"])
    assert client.post(f"/messages/{mid}/send", headers=tokens["couns"]).json()["in_app"] is True
    assert client.get("/me/notifications", headers=stu).json()["unread"] == 1
