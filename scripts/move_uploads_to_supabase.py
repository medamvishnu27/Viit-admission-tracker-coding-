"""One-time: copy certificate files from this machine's uploads/ folder into the Supabase bucket
and point the documents table at the bucket copies. Safe to run again (already-moved rows are skipped).
Local files are NOT deleted; remove the uploads/ folder yourself after checking the app.

Usage (from project root, with SUPABASE_SERVICE_KEY in .env):
    python -m scripts.move_uploads_to_supabase          # dry run: only lists what would move
    python -m scripts.move_uploads_to_supabase --apply
"""
import sys
from pathlib import Path

from sqlalchemy import text

from app.config import get_settings
from app.db.session import SessionLocal
from app.storage import PREFIX, StorageError, save_file


def main() -> int:
    apply = "--apply" in sys.argv
    s = get_settings()
    s.storage_backend = "supabase"  # this script always writes to Supabase
    moved = missing = 0
    with SessionLocal() as db:
        rows = db.execute(text("SELECT id, file_path FROM documents WHERE file_path NOT LIKE :p ORDER BY id"),
                          {"p": PREFIX + "%"}).all()
        for doc_id, stored in rows:
            path = Path(stored)
            if not path.exists():
                print(f"document {doc_id}: file not on this machine, skipped")
                missing += 1
                continue
            if not apply:
                print(f"document {doc_id}: would move {path.name}")
                continue
            try:
                new = save_file(path.read_bytes(), path.suffix.lower())
            except StorageError as e:
                print(f"document {doc_id}: FAILED ({e})")
                return 1
            db.execute(text("UPDATE documents SET file_path = :n WHERE id = :i"), {"n": new, "i": doc_id})
            db.commit()
            moved += 1
            print(f"document {doc_id}: moved")
    print(f"\n{'Moved' if apply else 'Would move'} {moved if apply else len(rows) - missing} file(s); "
          f"{missing} not on this machine (upload those again in the app).")
    if not apply:
        print("Run again with --apply to copy them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
