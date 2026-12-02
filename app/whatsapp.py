"""WhatsApp delivery through the WhatsApp Business (Meta Cloud) API.

Only called for messages staff already APPROVED (same rule as email). Messages that the college
starts must use a template approved by Meta, so the approved text is sent as the single body
variable {{1}} of WHATSAPP_TEMPLATE. Phone numbers are never logged in full.
"""
import logging
import re

import requests

from app.config import get_settings

log = logging.getLogger("viit.whatsapp")

# Meta rejects template variables with newlines/tabs or more than 4 spaces in a row; 1024 chars max.
MAX_PARAM_CHARS = 1000


class WhatsAppError(RuntimeError):
    pass


def normalize_phone(raw: str | None, country_code: str | None = None) -> str | None:
    """'+91 98765-43210' / '098765 43210' / '9876543210' -> '919876543210'. None if not usable."""
    if not raw:
        return None
    cc = country_code or get_settings().whatsapp_default_country_code
    plus = raw.strip().startswith("+")
    digits = re.sub(r"\D", "", raw)
    if plus:
        return digits if 10 <= len(digits) <= 15 else None
    if digits.startswith("00"):
        digits = digits[2:]
        return digits if 10 <= len(digits) <= 15 else None
    digits = digits.lstrip("0")
    if len(digits) == 10:  # local mobile number
        return cc + digits
    if digits.startswith(cc) and len(digits) == len(cc) + 10:
        return digits
    return None


def template_param(body: str) -> str:
    """Make free text safe for a template variable: one line, collapsed spaces, length-limited."""
    text = re.sub(r"\s*\n\s*", " | ", body.strip())
    text = re.sub(r"[\t ]+", " ", text)
    if len(text) > MAX_PARAM_CHARS:
        text = text[: MAX_PARAM_CHARS - 1].rstrip() + "…"
    return text


def masked(phone: str) -> str:
    return "*" * max(0, len(phone) - 4) + phone[-4:]


def whatsapp_configured() -> bool:
    s = get_settings()
    if s.whatsapp_mode == "console":
        return True
    return s.whatsapp_mode == "cloud" and bool(s.whatsapp_token and s.whatsapp_phone_number_id)


def send_whatsapp(to_phone: str, body: str) -> tuple[str, str | None]:
    """Returns (status, provider_message_id). status: sent | simulated | not_configured.
    Raises WhatsAppError when the API refuses or cannot be reached."""
    s = get_settings()
    number = normalize_phone(to_phone)
    if not number:
        raise WhatsAppError("invalid phone number")
    if s.whatsapp_mode == "console":
        log.info("WHATSAPP (console mode) to=%s template=%s\n%s", masked(number), s.whatsapp_template, body)
        return "simulated", None
    if not whatsapp_configured():
        return "not_configured", None

    payload = {
        "messaging_product": "whatsapp",
        "to": number,
        "type": "template",
        "template": {
            "name": s.whatsapp_template,
            "language": {"code": s.whatsapp_template_lang},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": template_param(body)}]}],
        },
    }
    url = f"https://graph.facebook.com/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages"
    try:
        r = requests.post(url, json=payload, timeout=s.whatsapp_timeout_seconds,
                          headers={"Authorization": f"Bearer {s.whatsapp_token}"})
    except requests.RequestException as e:
        raise WhatsAppError(f"{type(e).__name__}") from e
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            msg = f"{err.get('code', r.status_code)}: {err.get('message', '')}"[:150]
        except ValueError:
            msg = f"HTTP {r.status_code}"
        raise WhatsAppError(msg)
    try:
        msg_id = r.json()["messages"][0]["id"]
    except (ValueError, KeyError, IndexError):
        msg_id = None
    log.info("whatsapp sent to %s", masked(number))
    return "sent", msg_id
