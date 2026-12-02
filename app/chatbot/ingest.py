"""Chunk + embed a document into kb_chunks (used by the script and the admin upload)."""
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.chatbot.chunking import chunk_text
from app.chatbot.embeddings import embed_texts


def ingest_text(db: Session, source: str, content: str) -> int:
    """Replace all chunks of `source`. Returns the number of chunks. Caller commits."""
    chunks = chunk_text(content)
    if not chunks:
        return 0
    vectors = embed_texts(chunks)  # embed first: if Gemini fails, old chunks stay untouched
    db.execute(text("DELETE FROM kb_chunks WHERE source = :s"), {"s": source})
    for chunk, vec in zip(chunks, vectors):
        vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
        db.execute(
            text("INSERT INTO kb_chunks (source, content, embedding) "
                 "VALUES (:s, :c, CAST(:e AS vector))"),
            {"s": source, "c": chunk, "e": vec_str},
        )
    return len(chunks)
