"""LangGraph flow: guard -> retrieve -> confidence check -> generate -> (answer | hand-off).

Dependencies (retrieve_fn, generate_fn, translate_fn) are injected so the decision logic can be
tested without a database or the Gemini API. Telugu questions are also searched in English
(the FAQ is written in English), and the hand-off message is given in the user's language.
"""
import re
from typing import Callable, TypedDict

from langgraph.graph import END, StateGraph

from app.chatbot.language import HANDOFF_MESSAGE_TE, detect_language, has_telugu_script
from app.chatbot.llm import NO_ANSWER

HANDOFF_MESSAGE = (
    "I can't answer this reliably, so I've passed your question to our admissions counsellor. "
    "They will get back to you. You can share your phone number or email so they can reach you."
)

_HUMAN_PATTERNS = [
    r"\b(talk|speak|connect|chat)\b.*\b(human|person|counsell?or|agent|staff|someone|representative)\b",
    r"\b(human|real person|counsell?or|representative)\b",
    r"\bcall me\b",
    # Telugu (script and romanised): person / counsellor / talk to / call me
    r"మనిషి", r"వ్యక్తితో", r"కౌన్సెలర్", r"కౌన్సిలర్", r"మాట్లాడాల", r"ఫోన్ చేయండి", r"కాల్ చేయండి",
    r"\b(manishi|vyakthi|vyakti)\b", r"\bmatladali\b", r"\bcall cheyandi\b",
]


def wants_human(message: str) -> bool:
    m = message.lower()
    return any(re.search(p, m) for p in _HUMAN_PATTERNS)


def strip_no_answer(text: str) -> str:
    """Remove the NO_ANSWER marker the model sometimes appends to a real answer."""
    return re.sub(r"\s*\(?\b" + NO_ANSWER + r"\b\)?[.:!]*\s*", " ", text).strip()


def handoff_message(lang: str) -> str:
    return HANDOFF_MESSAGE_TE if lang == "te" else HANDOFF_MESSAGE


def merge_hits(*lists: list) -> list:
    """Combine hit lists, keeping the best score per chunk, best first."""
    best: dict = {}
    for hits in lists:
        for h in hits or []:
            key = (h.source, h.content)
            if key not in best or h.score > best[key].score:
                best[key] = h
    return sorted(best.values(), key=lambda h: h.score, reverse=True)


class ChatState(TypedDict, total=False):
    message: str
    lang: str  # en | te
    history: list[tuple[str, str]]
    hits: list  # objects with .source .content .score
    confidence: float
    answer: str
    handed_off: bool
    reason: str


def build_graph(
    retrieve_fn: Callable[[str], list],
    generate_fn: Callable[[str, list[str], list[tuple[str, str]]], str],
    min_score: float,
    translate_fn: Callable[[str], str | None] | None = None,
):
    def guard(state: ChatState) -> ChatState:
        lang = state.get("lang") or detect_language(state["message"])
        if wants_human(state["message"]):
            return {"lang": lang, "handed_off": True, "reason": "user_requested"}
        return {"lang": lang}

    def retrieve(state: ChatState) -> ChatState:
        hits = retrieve_fn(state["message"])
        if translate_fn and has_telugu_script(state["message"]):
            english = translate_fn(state["message"])
            if english:
                hits = merge_hits(hits, retrieve_fn(english))
        top = max((h.score for h in hits), default=0.0)
        return {"hits": hits, "confidence": top}

    def check_confidence(state: ChatState) -> ChatState:
        if not state.get("hits") or state["confidence"] < min_score:
            return {"handed_off": True, "reason": "low_confidence"}
        return {}

    def generate(state: ChatState) -> ChatState:
        contexts = [h.content for h in state["hits"]]
        answer = generate_fn(state["message"], contexts, state.get("history", []))
        if NO_ANSWER in answer:
            partial = strip_no_answer(answer)
            if len(partial) < 20:  # just "NO_ANSWER" (maybe with a word or two): a person must answer
                return {"handed_off": True, "reason": "model_unsure"}
            # The model answered from the FAQ but also flagged it as uncertain. Show its answer AND hand
            # the chat to a counsellor, so staff still confirm (the hand-off rule is never skipped).
            return {"answer": partial, "handed_off": True, "reason": "model_partial"}
        return {"answer": answer, "handed_off": False}

    def handoff(state: ChatState) -> ChatState:
        return {"answer": handoff_message(state.get("lang", "en")), "handed_off": True}

    def after_guard(state: ChatState) -> str:
        return "handoff" if state.get("handed_off") else "retrieve"

    def after_check(state: ChatState) -> str:
        return "handoff" if state.get("handed_off") else "generate"

    def after_generate(state: ChatState) -> str:
        # a partial answer is kept (it already counts as a hand-off); otherwise use the hand-off message
        return "handoff" if state.get("handed_off") and not state.get("answer") else END

    g = StateGraph(ChatState)
    g.add_node("guard", guard)
    g.add_node("retrieve", retrieve)
    g.add_node("check_confidence", check_confidence)
    g.add_node("generate", generate)
    g.add_node("handoff", handoff)
    g.set_entry_point("guard")
    g.add_conditional_edges("guard", after_guard, {"handoff": "handoff", "retrieve": "retrieve"})
    g.add_edge("retrieve", "check_confidence")
    g.add_conditional_edges(
        "check_confidence", after_check, {"handoff": "handoff", "generate": "generate"}
    )
    g.add_conditional_edges("generate", after_generate, {"handoff": "handoff", END: END})
    g.add_edge("handoff", END)
    return g.compile()
