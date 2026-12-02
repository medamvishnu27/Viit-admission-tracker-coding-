"""Email sender: no real network. All addresses are invented."""
import pytest

import app.notify as notify


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.sent, self.started, self.logged_in = host, port, [], False, None
        FakeSMTP.instances.append(self)

    def starttls(self, context=None): self.started = True
    def login(self, u, p): self.logged_in = (u, p)
    def send_message(self, m): self.sent.append(m)
    def quit(self): pass


@pytest.fixture
def smtp_env(monkeypatch):
    from app.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setenv("EMAIL_MODE", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASSWORD", "p")
    monkeypatch.setenv("SMTP_FROM", "admissions@viit.test")
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.instances.clear()
    yield
    get_settings.cache_clear()


def test_valid_email():
    assert notify.valid_email("a@b.co")
    for bad in ("", None, "a@b", "a b@c.co", "a@b.co,x@y.co", "a@b.co\nBcc: x@y.co", "<a@b.co>"):
        assert not notify.valid_email(bad), bad


def test_smtp_message_headers(smtp_env):
    assert notify.send_email("stu@t.test", "Hello there", reply_to="couns@t.test") == "sent"
    s = FakeSMTP.instances[0]
    assert s.started and s.logged_in == ("u", "p")
    m = s.sent[0]
    assert m["From"] == "VIIT Admissions <admissions@viit.test>"
    assert m["To"] == "stu@t.test" and m["Reply-To"] == "couns@t.test"
    assert "Hello there" in m.get_content() and "never ask for your password" in m.get_content()


def test_rejects_header_injection(smtp_env):
    with pytest.raises(ValueError):
        notify.send_email("a@b.co\nBcc: evil@x.co", "hi")
    assert not FakeSMTP.instances


def test_bad_reply_to_is_dropped(smtp_env):
    notify.send_email("stu@t.test", "hi", reply_to="bad\nBcc: x@y.co")
    assert FakeSMTP.instances[0].sent[0]["Reply-To"] is None


def test_not_configured_and_console(monkeypatch):
    from app.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setenv("EMAIL_MODE", "smtp")
    monkeypatch.setenv("SMTP_HOST", "")
    assert notify.send_email("stu@t.test", "hi") == "not_configured"
    get_settings.cache_clear()
    monkeypatch.setenv("EMAIL_MODE", "console")
    assert notify.send_email("stu@t.test", "hi") == "simulated"
    get_settings.cache_clear()


def test_student_doc_status_wording():
    from app.student_api import student_doc_status as f
    assert f([]) == "received"
    assert f(["pending"]) == "under_review"
    assert f(["approved", "approved"]) == "checked"
    assert f(["approved", "pending"]) == "under_review"
    assert f(["pending", "doc_requested"]) == "upload_again"
    assert f(["rejected", "approved"]) == "needs_attention"
