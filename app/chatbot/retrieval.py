from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.chatbot.embeddings import embed_query


@dataclass
class Hit:
    source: str
    content: str
    score: float  # cosine similarity, higher is better


def retrieve(db: Session, query: str, k: int = 4) -> list[Hit]:
    vec = embed_query(query)
    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    rows = db.execute(
        text(
            "SELECT source, content, 1 - (embedding <=> CAST(:e AS vector)) AS score "
            "FROM kb_chunks ORDER BY embedding <=> CAST(:e AS vector) LIMIT :k"
        ),
        {"e": vec_str, "k": k},
    ).all()
    return [Hit(source=r[0], content=r[1], score=float(r[2])) for r in rows]
