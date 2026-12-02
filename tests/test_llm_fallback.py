from google.genai import errors

from app.chatbot import llm
from app.config import Settings


def test_model_order_dedupes():
    s = Settings(gemini_chat_model="a", gemini_fallback_models="b, a ,c")
    assert s.chat_models == ["a", "b", "c"]


class _Err(errors.ServerError):
    def __init__(self):
        pass


def test_falls_back_then_raises(monkeypatch):
    tried = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            tried.append(model)
            raise _Err()

    class FakeClient:
        def __init__(self, **kw):
            self.models = FakeModels()

    monkeypatch.setattr(llm.genai, "Client", FakeClient)
    monkeypatch.setattr(
        llm, "get_settings",
        lambda: Settings(google_api_key="x", gemini_chat_model="m1", gemini_fallback_models="m2,m3"),
    )
    try:
        llm.generate_answer("q", ["ctx"], [])
        assert False, "should raise"
    except llm.LLMUnavailable:
        pass
    assert tried == ["m1", "m2", "m3"]
