"""Split knowledge-base text into chunks for embedding. Pure Python, easy to test."""
import re


def chunk_text(text: str, max_chars: int = 800) -> list[str]:
    """Split on blank lines / headings, then pack paragraphs up to max_chars.

    Keeps the most recent heading at the top of each chunk so a chunk like
    a fee table still says which section it belongs to.
    """
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    chunks: list[str] = []
    heading = ""
    current = ""

    def flush():
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for block in blocks:
        if block.startswith("#"):
            flush()
            heading = block.splitlines()[0].lstrip("# ").strip()
            current = block + "\n\n"
            continue
        # hard-split oversized blocks
        pieces = [block[i : i + max_chars] for i in range(0, len(block), max_chars)] or [block]
        for piece in pieces:
            if len(current) + len(piece) > max_chars and current.strip():
                flush()
                if heading:
                    current = f"({heading})\n"
            current += piece + "\n\n"
    flush()
    return chunks
