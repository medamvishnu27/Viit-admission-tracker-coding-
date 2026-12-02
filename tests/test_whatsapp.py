"""WhatsApp sender: no real network. All numbers are invented."""
import pytest

import app.whatsapp as wa


@pytest.fixture
def settings_env(monkeypatch):
    from app.config import get_settings

    def apply(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield apply
    get_settings.cache_clear()


@pytest.mark.parametrize("raw,out", [
    ("9876543210", "919876543210"),
    ("098765 43210", "919876543210"),
    ("+91 98765-43210", "919876543210"),
    ("919876543210", "919876543210"),
    ("0091 98765 43210", "919876543210"),
    ("+1 415 555 0100", "14155550100"),
    ("12345", None),
    ("", None),
    (None, None),
    ("98765432", None),
])
def test_normalize_phone(raw, out):
    assert wa.normalize_phone(raw, "91") == out


def test_template_param_is_single_line_and_limited():
    p = wa.template_param("Dear Asha,\n\n  Please   upload\tyour TC.\n")
    assert "\n" not in p and "\t" not in p and "  " not in p
    assert p.startswith("Dear Asha,") and "Please upload your TC." in p
    assert len(wa.template_param("x" * 5000)) <= wa.MAX_PARAM_CHARS


def test_masked():
    assert wa.masked("919876543210") == "********3210"


def test_off_mode_is_not_configured(settings_env):
    settings_env(WHATSAPP_MODE="off")
    assert not wa.whatsapp_configured()
    assert wa.send_whatsapp("9876543210", "hi") == ("not_configured", None)


def test_console_mode_simulates(settings_env):
    settings_env(WHATSAPP_MODE="console")
    assert wa.whatsapp_configured()
    assert wa.send_whatsapp("9876543210", "hi") == ("simulated", None)


def test_invalid_number_raises(settings_env):
    settings_env(WHATSAPP_MODE="console")
    with pytest.raises(wa.WhatsAppError):
        wa.send_whatsapp("12", "hi")


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def test_cloud_mode_sends_approved_template(settings_env, monkeypatch):
    settings_env(WHATSAPP_MODE="cloud", WHATSAPP_TOKEN="tok", WHATSAPP_PHONE_NUMBER_ID="123",
                 WHATSAPP_TEMPLATE="viit_update", WHATSAPP_TEMPLATE_LANG="en")
    seen = {}

    def fake_post(url, json=None, timeout=None, headers=None):
        seen.update(url=url, json=json, headers=headers)
        return FakeResp(200, {"messages": [{"id": "wamid.ABC"}]})

    monkeypatch.setattr(wa.requests, "post", fake_post)
    assert wa.send_whatsapp("+91 98765 43210", "Line one\nLine two") == ("sent", "wamid.ABC")
    assert seen["url"].endswith("/123/messages")
    assert seen["headers"]["Authorization"] == "Bearer tok"
    body = seen["json"]
    assert body["to"] == "919876543210" and body["type"] == "template"
    assert body["template"]["name"] == "viit_update"
    assert body["template"]["components"][0]["parameters"][0]["text"] == "Line one | Line two"


def test_cloud_mode_api_error_raises(settings_env, monkeypatch):
    settings_env(WHATSAPP_MODE="cloud", WHATSAPP_TOKEN="tok", WHATSAPP_PHONE_NUMBER_ID="123")
    monkeypatch.setattr(wa.requests, "post", lambda *a, **k: FakeResp(400, {"error": {"code": 132001, "message": "Template does not exist"}}))
    with pytest.raises(wa.WhatsAppError, match="132001"):
        wa.send_whatsapp("9876543210", "hi")


def test_cloud_mode_without_credentials_not_configured(settings_env):
    settings_env(WHATSAPP_MODE="cloud", WHATSAPP_TOKEN="", WHATSAPP_PHONE_NUMBER_ID="")
    assert wa.send_whatsapp("9876543210", "hi") == ("not_configured", None)
