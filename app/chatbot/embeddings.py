"""Gemini embeddings (768 dims) used for both ingestion and chat retrieval."""
from google import genai
from google.genai import types

from app.config import get_settings


def _client() -> genai.Client:
    s = get_settings()
    if not s.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set in .env")
    return genai.Client(api_key=s.google_api_key)


def embed_texts(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    s = get_settings()
    client = _client()
    out: list[list[float]] = []
    for i in range(0, len(texts), 50):  # batch to stay under API limits
        batch = texts[i : i + 50]
        res = client.models.embed_content(
            model=s.gemini_embed_model,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type=task_type, output_dimensionality=s.embed_dim
            ),
        )
        out.extend(e.values for e in res.embeddings)
    return out


def embed_query(text: str) -> list[float]:
    return embed_texts([text], task_type="RETRIEVAL_QUERY")[0]
