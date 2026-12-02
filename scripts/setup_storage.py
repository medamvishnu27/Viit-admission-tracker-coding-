"""Create the private Supabase Storage bucket and check that upload + download work.

Usage (from project root, after setting SUPABASE_SERVICE_KEY in .env):
    python -m scripts.setup_storage
"""
from app.config import get_settings
from app.storage import StorageError, create_bucket, read_file, supabase_url


def main() -> int:
    s = get_settings()
    try:
        print("Supabase project:", supabase_url())
        print(f"Bucket '{s.supabase_bucket}':", create_bucket(), "(private)")
        # round trip with a tiny test file, always through Supabase regardless of STORAGE_BACKEND
        import requests
        from app.storage import _headers, _object_url
        name = "_setup_check.png"
        body = b"\x89PNG\r\n\x1a\n setup check"
        r = requests.post(_object_url(s.supabase_bucket, name), data=body, timeout=30,
                          headers=_headers({"Content-Type": "image/png", "x-upsert": "true"}))
        if r.status_code >= 300:
            raise StorageError(f"test upload refused ({r.status_code}): {r.text[:200]}")
        data, _ = read_file(f"supabase://{s.supabase_bucket}/{name}")
        assert data == body, "downloaded bytes differ"
        requests.delete(_object_url(s.supabase_bucket, name), headers=_headers(), timeout=30)
        print("Upload and download work.")
        if s.storage_backend != "supabase":
            print("Now set STORAGE_BACKEND=supabase in .env (and on Render) and restart.")
        return 0
    except StorageError as e:
        print("FAILED:", e)
        print("Check SUPABASE_SERVICE_KEY (Supabase -> Project Settings -> API keys -> secret / service_role key).")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
