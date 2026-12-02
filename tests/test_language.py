"""Telugu + English chat: detection, hand-off wording, Telugu search path. No network."""
import json
from pathlib import Path

import pytest

from app.chatbot.graph import HANDOFF_MESSAGE, build_graph, merge_hits, wants_human
from app.chatbot.language import HANDOFF_MESSAGE_TE, detect_language, has_telugu_script


class H:
    def __init__(self, score, content="Tuition is Rs. 1,00,000 per year.", source="faq.md"):
        self.score, self.content, self.source = score, content, source


@pytest.mark.parametrize("text,lang", [
    ("What is the fee for CSE?", "en"),
    ("CSE ఫీజు ఎంత?", "te"),
    ("హాస్టల్ సౌకర్యం ఉందా?", "te"),
    ("CSE fees entha andi?", "te"),
    ("admission ki documents enti kavali", "te"),
    ("Is hostel available?", "en"),
    ("ok", "en"),
])
def test_detect_language(text, lang):
    assert detect_language(text) == lang


@pytest.mark.parametrize("msg", [
    "నేను కౌన్సెలర్‌తో మాట్లాడాలి", "ఒక మనిషితో మాట్లాడాలి", "దయచేసి నాకు కాల్ చేయండి",
    "counsellor tho matladali", "naaku call cheyandi",
])
def test_wants_human_telugu(msg):
    assert wants_human(msg)


def test_telugu_question_not_mistaken_for_human_request():
    assert not wants_human("CSE ఫీజు ఎంత?")


def _graph(hits_by_query, translate=None, answer="ఫీజు రూ. 1,00,000."):
    calls = []

    def retrieve_fn(q):
        calls.append(q)
        return hits_by_query.get(q, [])

    return build_graph(retrieve_fn, lambda q, c, h: answer, 0.55, translate_fn=translate), calls


def test_telugu_low_confidence_gets_telugu_handoff_message():
    g, _ = _graph({})
    out = g.invoke({"message": "మెరైన్ ఇంజనీరింగ్ ఉందా?", "history": []})
    assert out["handed_off"] and out["answer"] == HANDOFF_MESSAGE_TE and out["lang"] == "te"


def test_english_handoff_message_unchanged():
    g, _ = _graph({})
    out = g.invoke({"message": "Do you offer marine engineering?", "history": []})
    assert out["answer"] == HANDOFF_MESSAGE and out["lang"] == "en"


def test_telugu_script_is_also_searched_in_english():
    q = "CSE ఫీజు ఎంత?"
    g, calls = _graph({q: [H(0.40)], "What is the CSE fee?": [H(0.82)]},
                      translate=lambda t: "What is the CSE fee?")
    out = g.invoke({"message": q, "history": []})
    assert calls == [q, "What is the CSE fee?"]
    assert out["handed_off"] is False and out["confidence"] == pytest.approx(0.82)


def test_translation_failure_falls_back_to_original_search():
    q = "CSE ఫీజు ఎంత?"
    g, calls = _graph({q: [H(0.30)]}, translate=lambda t: None)
    out = g.invoke({"message": q, "history": []})
    assert calls == [q] and out["handed_off"] and out["reason"] == "low_confidence"


def test_english_question_is_not_translated():
    seen = []
    g, calls = _graph({"fees?": [H(0.9)]}, translate=lambda t: seen.append(t) or "x")
    g.invoke({"message": "fees?", "history": []})
    assert seen == [] and calls == ["fees?"]


def test_answer_with_appended_no_answer_is_kept_and_still_handed_off():
    """Seen with Gemini in Telugu: a correct answer followed by NO_ANSWER. The visitor gets the
    answer, and a counsellor is still asked to confirm (hand-off logged)."""
    real = "CSE ట్యూషన్ ఫీజు సంవత్సరానికి Rs. 1,00,000. వివరాలకు కౌన్సెలర్‌ను సంప్రదించండి. NO_ANSWER"
    g, _ = _graph({"CSE ఫీజు ఎంత?": [H(0.72)]}, answer=real)
    out = g.invoke({"message": "CSE ఫీజు ఎంత?", "history": []})
    assert out["handed_off"] is True and out["reason"] == "model_partial"
    assert "Rs. 1,00,000" in out["answer"] and "NO_ANSWER" not in out["answer"]


@pytest.mark.parametrize("reply", ["NO_ANSWER", " NO_ANSWER. ", "(NO_ANSWER)", "Sorry. NO_ANSWER"])
def test_bare_no_answer_still_gets_handoff_message(reply):
    g, _ = _graph({"fees?": [H(0.9)]}, answer=reply)
    out = g.invoke({"message": "fees?", "history": []})
    assert out["handed_off"] and out["reason"] == "model_unsure" and out["answer"] == HANDOFF_MESSAGE


def test_merge_hits_keeps_best_score_per_chunk():
    a, b = H(0.4, "same"), H(0.7, "same")
    c = H(0.5, "other")
    out = merge_hits([a, c], [b])
    assert [h.score for h in out] == [0.7, 0.5]


def test_telugu_test_questions_file():
    """The Telugu FAQ test set must stay valid: Telugu text, and each expected section exists in the FAQ."""
    data = json.loads(Path("data/kb/telugu_test_questions.json").read_text(encoding="utf-8"))
    faq = Path("data/kb/sample_faq.md").read_text(encoding="utf-8")
    sections = {line.lstrip("# ").strip() for line in faq.splitlines() if line.startswith("# ")}
    assert len(data["questions"]) >= 15
    for item in data["questions"]:
        assert has_telugu_script(item["question"]) or detect_language(item["question"]) == "te", item
        assert item["expected_section"] in sections or item["expected_section"] == "HANDOFF", item
