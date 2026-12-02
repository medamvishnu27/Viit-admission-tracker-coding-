"""Quick retrieval check:  python -m scripts.search_test "what is the fee for CSE?" """
import sys

from sqlalchemy import text

from app.chatbot.embeddings import embed_query
from app.db.session import SessionLocal


def main() -> None:
    q = " ".join(sys.argv[1:]) or "What documents are needed for admission?"
    vec = embed_query(q)
    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    with SessionLocal() as db:
        rows = db.execute(
            text(
                "SELECT source, content, 1 - (embedding <=> CAST(:e AS vector)) AS score "
                "FROM kb_chunks ORDER BY embedding <=> CAST(:e AS vector) LIMIT 3"
            ),
            {"e": vec_str},
        ).all()
    print(f"Q: {q}\n")
    for source, content, score in rows:
        print(f"[{score:.2f}] {source}\n{content[:300]}\n---")


if __name__ == "__main__":
    main()
