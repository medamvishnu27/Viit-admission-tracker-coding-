"""Load FAQ/fee documents from data/kb/ into kb_chunks.

Run from the project root:   python -m scripts.ingest_kb
Re-running replaces chunks for each source file (no duplicates).
Admins can also upload these files from the web app (Knowledge base page).
"""
import sys
from pathlib import Path

from sqlalchemy import text

from app.chatbot.ingest import ingest_text
from app.db.session import SessionLocal

KB_DIR = Path("data/kb")


def main() -> int:
    files = sorted(list(KB_DIR.glob("*.md")) + list(KB_DIR.glob("*.txt")))
    if not files:
        print(f"No .md/.txt files found in {KB_DIR}/")
        return 1

    with SessionLocal() as db:
        for f in files:
            n = ingest_text(db, f.name, f.read_text(encoding="utf-8"))
            db.commit()
            print(f"{f.name}: {n} chunks loaded")
        total = db.execute(text("SELECT count(*) FROM kb_chunks")).scalar()
        print(f"Total chunks in kb_chunks: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
