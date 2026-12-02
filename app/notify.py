"""Delivery of approved messages: email + in-app notification.

Only called after staff approved the message. Email goes from ONE official address (SMTP_FROM);
the approving staff member's address is set as Reply-To so replies reach a real person.
"""
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings

log = logging.getLogger("viit.notify")
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")

SUBJECT = "Message from VIIT Admissions"
FOOTER = (
    "\n\n--\nVIIT Admissions Office, Visakhapatnam\n"
    "This message was approved by our admissions staff. "
    "VIIT will never ask for your password or payment details by email."
)


def valid_email(v: str | None) -> bool:
    return bool(v) and len(v) <= 120 and bool(_EMAIL.match(v.strip()))


def email_configured() -> bool:
    s = get_settings()
    if s.email_mode == "console":
        return True
    return bool(s.smtp_host and s.smtp_from)


def send_email(to_addr: str, body: str, reply_to: str | None = None, subject: str = SUBJECT) -> str:
    """Returns 'sent', 'simulated' or 'not_configured'. Raises on SMTP failure."""
    s = get_settings()
    if not valid_email(to_addr):
        raise ValueError("invalid recipient address")
    if s.email_mode == "console":
        log.info("EMAIL (console mode) to=%s reply_to=%s\n%s", to_addr, reply_to, body)
        return "simulated"
    if not (s.smtp_host and s.smtp_from):
        return "not_configured"

    msg = EmailMessage()  # rejects newlines in headers, so no header injection
    msg["From"] = f"{s.smtp_from_name} <{s.smtp_from}>"
    msg["To"] = to_addr.strip()
    msg["Subject"] = subject
    if reply_to and valid_email(reply_to):
        msg["Reply-To"] = reply_to
    msg.set_content(body + FOOTER)

    ctx = ssl.create_default_context()
    if s.smtp_port == 465:
        server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds, context=ctx)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
    try:
        if s.smtp_port != 465:
            server.starttls(context=ctx)
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return "sent"
