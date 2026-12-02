import pytest
from fastapi.testclient import TestClient
from jose import JWTError

from app.auth import create_access_token, decode_token, hash_password, verify_password
from app.verification.router import detect_mime

SECRET = "x" * 40


def test_password_hash_roundtrip():
    h = hash_password("CorrectHorse123")
    assert h != "CorrectHorse123"
    assert verify_password("CorrectHorse123", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", "not-a-hash")


def test_token_roundtrip_and_rejects_tampering():
    t = create_access_token(7, secret=SECRET)
    assert decode_token(t, secret=SECRET) == 7
    with pytest.raises(JWTError):
        decode_token(t, secret="y" * 40)
    with pytest.raises(JWTError):
        decode_token(t + "x", secret=SECRET)


def test_expired_token_rejected():
    t = create_access_token(7, secret=SECRET, minutes=-1)
    with pytest.raises(JWTError):
        decode_token(t, secret=SECRET)


def test_default_secret_refused():
    with pytest.raises(RuntimeError):
        create_access_token(1, secret="change-me")


def test_detect_mime_uses_bytes_not_filename():
    assert detect_mime(b"%PDF-1.7 ...") == "application/pdf"
    assert detect_mime(b"\xff\xd8\xff\xe0abc") == "image/jpeg"
    assert detect_mime(b"\x89PNG\r\n\x1a\nabc") == "image/png"
    assert detect_mime(b"MZ\x90\x00 an exe renamed .pdf") is None
    assert detect_mime(b"") is None


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/applicants"), ("post", "/applicants"), ("get", "/flags"),
        ("post", "/flags/1/review"), ("get", "/documents/1/file"),
        ("get", "/applicants/1/verification"), ("post", "/applicants/1/documents"),
        ("get", "/auth/me"),
    ],
)
def test_staff_endpoints_require_login(method, path):
    import app.main as m
    c = TestClient(m.app)
    r = getattr(c, method)(path)
    assert r.status_code == 401, f"{method.upper()} {path} returned {r.status_code}"
