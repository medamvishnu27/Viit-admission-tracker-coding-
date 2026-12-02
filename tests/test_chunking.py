from app.chatbot.chunking import chunk_text


def test_chunks_not_empty_and_bounded():
    text = "# Fees\n\n" + ("Tuition is paid yearly. " * 100)
    chunks = chunk_text(text, max_chars=500)
    assert len(chunks) > 1
    assert all(c.strip() for c in chunks)
    assert all(len(c) < 700 for c in chunks)


def test_heading_kept_in_later_chunks():
    text = "# Fees\n\n" + ("word " * 400)
    chunks = chunk_text(text, max_chars=300)
    assert chunks[0].startswith("# Fees")
    assert any(c.startswith("(Fees)") for c in chunks[1:])


def test_empty_text():
    assert chunk_text("") == []
