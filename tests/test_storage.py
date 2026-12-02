"""File storage: local folder and private Supabase bucket. No network: requests is faked."""
import pytest

import app.storage as st
from app.config import get_settings


@pytest.fixture
def env(monkeypatch):
    def apply(**kv):
        for k, v in kv.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()
    yield apply
    get_settings.cache_clear()


class Resp:
    def __init__(self, status, content=b"", text=""):
        self.status_code, self.content, self.text = status, content, text


def test_local_round_trip(env, tmp_path, monkeypatch):
    env(STORAGE_BACKEND="local")
    monkeypatch.setattr(st, "UPLOAD_DIR", tmp_path / "uploads")
    stored = st.save_file(b"%PDF-1.4 hi", ".pdf")
    assert stored.endswith(".pdf") and not stored.startswith("supabase://")
    assert st.read_file(stored) == (b"%PDF-1.4 hi", "application/pdf")
    with pytest.raises(st.FileMissing):
        st.read_file(str(tmp_path / "uploads" / "nope.png"))
    with pytest.raises(st.FileMissing):  # outside the uploads folder is never served
        st.read_file(str(tmp_path / "secret.png"))


def test_url_worked_out_from_pooler_database_url(env):
    env(SUPABASE_URL="", DATABASE_URL="postgresql+psycopg://postgres.abcdefghijklmnopqrst:pw@aws-0-x.pooler.supabase.com:5432/postgres")
    assert st.supabase_url() == "https://abcdefghijklmnopqrst.supabase.co"
    env(SUPABASE_URL="https://custom.example.co/")
    assert st.supabase_url() == "https://custom.example.co"


def test_supabase_upload_and_download(env, monkeypatch):
    env(STORAGE_BACKEND="supabase", SUPABASE_URL="https://proj.supabase.co", SUPABASE_SERVICE_KEY="sb_secret_abc",
        SUPABASE_BUCKET="documents")
    calls = []

    def post(url, data=None, timeout=None, headers=None, json=None):
        calls.append(("POST", url, headers, data))
        return Resp(200)

    def get(url, headers=None, timeout=None):
        calls.append(("GET", url, headers, None))
        return Resp(200, content=b"\x89PNG data")

    monkeypatch.setattr(st.requests, "post", post)
    monkeypatch.setattr(st.requests, "get", get)
    stored = st.save_file(b"\x89PNG data", ".png")
    assert stored.startswith("supabase://documents/") and stored.endswith(".png")
    method, url, headers, data = calls[0]
    assert url.startswith("https://proj.supabase.co/storage/v1/object/documents/") and data == b"\x89PNG data"
    assert headers["apikey"] == "sb_secret_abc" and "Authorization" not in headers  # new-style key
    assert headers["Content-Type"] == "image/png" and headers["x-upsert"] == "false"
    assert st.read_file(stored) == (b"\x89PNG data", "image/png")


def test_legacy_service_role_jwt_also_sent_as_bearer(env):
    env(SUPABASE_SERVICE_KEY="eyJhbGciOi.legacy.jwt")
    assert st._headers()["Authorization"] == "Bearer eyJhbGciOi.legacy.jwt"


def test_supabase_errors(env, monkeypatch):
    env(STORAGE_BACKEND="supabase", SUPABASE_URL="https://proj.supabase.co", SUPABASE_SERVICE_KEY="k")
    monkeypatch.setattr(st.requests, "post", lambda *a, **k: Resp(403, text="Unauthorized"))
    with pytest.raises(st.StorageError):
        st.save_file(b"x", ".png")
    monkeypatch.setattr(st.requests, "get", lambda *a, **k: Resp(404))
    with pytest.raises(st.FileMissing):
        st.read_file("supabase://documents/abc.png")
    for bad in ("supabase://documents/../x.png", "supabase://documents/a/b.png", "supabase://", "supabase:///x.png"):
        with pytest.raises(st.FileMissing):
            st.read_file(bad)
    env(SUPABASE_SERVICE_KEY="")
    with pytest.raises(st.StorageError):
        st.save_file(b"x", ".png")
