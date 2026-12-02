"""The rate-limit key must be the visitor, not the hosting proxy, and must not trust X-Forwarded-For."""
from starlette.requests import Request

from app.config import get_settings
from app.ratelimit import client_ip


def _req(headers: dict, host="10.0.0.5") -> Request:
    return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
                    "client": (host, 1234), "method": "GET", "path": "/", "query_string": b""})


def test_without_header_setting_uses_socket_address(monkeypatch):
    monkeypatch.setenv("CLIENT_IP_HEADER", ""); get_settings.cache_clear()
    try:
        assert client_ip(_req({"X-Forwarded-For": "1.2.3.4"})) == "10.0.0.5"  # spoofable header ignored
    finally:
        get_settings.cache_clear()


def test_render_true_client_ip(monkeypatch):
    monkeypatch.setenv("CLIENT_IP_HEADER", "True-Client-IP"); get_settings.cache_clear()
    try:
        assert client_ip(_req({"True-Client-IP": "49.36.1.2", "X-Forwarded-For": "6.6.6.6, 49.36.1.2"})) == "49.36.1.2"
        assert client_ip(_req({})) == "10.0.0.5"  # header missing: fall back, never crash
    finally:
        get_settings.cache_clear()
