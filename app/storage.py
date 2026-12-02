"""Where uploaded certificate files are kept.

STORAGE_BACKEND=local     files in the server's uploads/ folder (default; fine on one PC or a server with a disk)
STORAGE_BACKEND=supabase  files in a PRIVATE Supabase Storage bucket, next to the database

Files are never public: they are only read by this server (with the service key) after the app's own
staff/student permission checks. The documents table stores either a local path or "supabase://<bucket>/<name>".
"""
import logging
import re
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

from app.config import get_settings

log = logging.getLogger("viit.storage")

UPLOAD_DIR = Path("uploads")
PREFIX = "supabase://"
MIME_BY_EXT = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".png": "image/png"}


class StorageError(RuntimeError):
    pass


class FileMissing(StorageError):
    pass


def supabase_url() -> str:
    """SUPABASE_URL, or worked out from the pooler DATABASE_URL (user 'postgres.<project-ref>')."""
    s = get_settings()
    if s.supabase_url:
        return s.supabase_url.rstrip("/")
    user = urlparse(s.database_url.replace("postgresql+psycopg://", "postgresql://")).username or ""
    m = re.fullmatch(r"postgres\.([a-z0-9]{10,40})", user)
    if m:
        return f"https://{m.group(1)}.supabase.co"
    raise StorageError("SUPABASE_URL is not set (and could not be worked out from DATABASE_URL)")


def _headers(extra: dict | None = None) -> dict:
    key = get_settings().supabase_service_key.strip()
    if not key:
        raise StorageError("SUPABASE_SERVICE_KEY is not set")
    h = {"apikey": key}
    if key.startswith("eyJ"):  # legacy service_role JWT; new sb_secret_ keys only go in 'apikey'
        h["Authorization"] = f"Bearer {key}"
    h.update(extra or {})
    return h


def _object_url(bucket: str, name: str) -> str:
    return f"{supabase_url()}/storage/v1/object/{quote(bucket)}/{quote(name)}"


def save_file(data: bytes, ext: str) -> str:
    """Store the bytes under a random name. Returns what to save in documents.file_path."""
    name = f"{uuid.uuid4().hex}{ext}"  # never the client's file name
    s = get_settings()
    if s.storage_backend == "supabase":
        try:
            r = requests.post(
                _object_url(s.supabase_bucket, name), data=data, timeout=30,
                headers=_headers({"Content-Type": MIME_BY_EXT.get(ext, "application/octet-stream"), "x-upsert": "false"}),
            )
        except requests.RequestException as e:
            raise StorageError(type(e).__name__) from e
        if r.status_code >= 300:
            raise StorageError(f"upload refused ({r.status_code}): {r.text[:150]}")
        return f"{PREFIX}{s.supabase_bucket}/{name}"
    UPLOAD_DIR.mkdir(exist_ok=True)
    path = UPLOAD_DIR / name
    path.write_bytes(data)
    return str(path)


def read_file(stored: str) -> tuple[bytes, str]:
    """Return (bytes, mime type) for a documents.file_path value. Raises FileMissing."""
    if stored.startswith(PREFIX):
        bucket, _, name = stored[len(PREFIX):].partition("/")
        if not bucket or not name or "/" in name or ".." in name:
            raise FileMissing("bad storage path")
        try:
            r = requests.get(_object_url(bucket, name), headers=_headers(), timeout=30)
        except requests.RequestException as e:
            raise StorageError(type(e).__name__) from e
        if r.status_code in (400, 404):
            raise FileMissing("not in the bucket")
        if r.status_code >= 300:
            raise StorageError(f"download refused ({r.status_code})")
        return r.content, MIME_BY_EXT.get(Path(name).suffix.lower(), "application/octet-stream")
    path = Path(stored).resolve()
    if UPLOAD_DIR.resolve() not in path.parents or not path.exists():
        raise FileMissing("not on this server")
    return path.read_bytes(), MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")


def create_bucket() -> str:
    """Create the private bucket if it does not exist (used by scripts/setup_storage.py)."""
    s = get_settings()
    r = requests.post(
        f"{supabase_url()}/storage/v1/bucket", headers=_headers({"Content-Type": "application/json"}), timeout=30,
        json={"id": s.supabase_bucket, "name": s.supabase_bucket, "public": False,
              "file_size_limit": 10 * 1024 * 1024, "allowed_mime_types": list(MIME_BY_EXT.values())},
    )
    if r.status_code < 300:
        return "created"
    if r.status_code in (400, 409) and "exist" in r.text.lower():
        return "already exists"
    raise StorageError(f"could not create bucket ({r.status_code}): {r.text[:200]}")
