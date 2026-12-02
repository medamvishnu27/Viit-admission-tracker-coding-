import pytest
from pydantic import ValidationError

from app.chatbot.graph import HANDOFF_MESSAGE, build_graph, wants_human
from app.chatbot.llm import NO_ANSWER
from app.chatbot.schemas import ChatRequest


class H:
    def __init__(self, score, content="Tuition is Rs. 1,00,000 per year.", source="faq.md"):
        self.score, self.content, self.source = score, content, source


def make(hits, answer="Tuition is Rs. 1,00,000 per year.", min_score=0.55):
    calls = {"retrieve": 0, "generate": 0}

    def retrieve_fn(q):
        calls["retrieve"] += 1
        return hits

    def generate_fn(q, ctx, hist):
        calls["generate"] += 1
        return answer

    return build_graph(retrieve_fn, generate_fn, min_score), calls


def run(graph, msg):
    return graph.invoke({"message": msg, "history": []})


def test_good_retrieval_returns_answer():
    g, calls = make([H(0.8)])
    out = run(g, "What is the fee?")
    assert out["handed_off"] is False
    assert "1,00,000" in out["answer"]
    assert calls["generate"] == 1


def test_low_confidence_hands_off_without_calling_model():
    g, calls = make([H(0.30)])
    out = run(g, "Do you offer Marine Engineering?")
    assert out["handed_off"] is True
    assert out["reason"] == "low_confidence"
    assert out["answer"] == HANDOFF_MESSAGE
    assert calls["generate"] == 0


def test_no_hits_hands_off():
    g, _ = make([])
    out = run(g, "anything")
    assert out["handed_off"] and out["reason"] == "low_confidence"


def test_user_asks_for_human_skips_retrieval():
    g, calls = make([H(0.9)])
    out = run(g, "I want to talk to a counsellor")
    assert out["handed_off"] is True
    assert out["reason"] == "user_requested"
    assert calls["retrieve"] == 0


def test_model_says_no_answer_hands_off():
    g, _ = make([H(0.9)], answer=NO_ANSWER)
    out = run(g, "Will I get a fee concession with rank 5000?")
    assert out["handed_off"] is True
    assert out["reason"] == "model_unsure"
    assert out["answer"] == HANDOFF_MESSAGE


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("connect me to a human", True),
        ("can I speak to someone from the admissions staff", True),
        ("call me back", True),
        ("What is the hostel fee?", False),
        ("Which courses are available?", False),
    ],
)
def test_wants_human(msg, expected):
    assert wants_human(msg) is expected


def test_request_validation():
    ok = ChatRequest(session_id="abcd1234", message="  hello  ")
    assert ok.message == "hello"
    with pytest.raises(ValidationError):
        ChatRequest(session_id="short", message="hi")
    with pytest.raises(ValidationError):
        ChatRequest(session_id="abcd1234", message="   ")
    with pytest.raises(ValidationError):
        ChatRequest(session_id="abcd1234", message="x" * 1001)
    with pytest.raises(ValidationError):
        ChatRequest(session_id="abcd1234", message="hi", phone="abc")
    with pytest.raises(ValidationError):
        ChatRequest(session_id="abcd1234", message="hi", source="tiktok")
