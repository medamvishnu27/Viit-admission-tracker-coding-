"""Check how well the chatbot finds FAQ answers for Telugu questions (uses the real DB + Gemini).

Usage (from project root, after the FAQ is uploaded):
    python -m scripts.eval_telugu
    python -m scripts.eval_telugu --answers     # also generate the answer text (slower)

For each question in data/kb/telugu_test_questions.json it prints the best match score,
whether the expected FAQ section was found, and whether the bot would hand off.
Questions marked HANDOFF must be handed to a counsellor (the scholarship one only passes with
--answers, because there the model itself must refuse). No student data is involved.
"""
import json
import sys
from pathlib import Path

from app.chatbot.graph import build_graph
from app.chatbot.llm import generate_answer, translate_to_english
from app.chatbot.retrieval import retrieve
from app.config import get_settings
from app.db.session import SessionLocal


def main() -> int:
    with_answers = "--answers" in sys.argv
    data = json.loads(Path("data/kb/telugu_test_questions.json").read_text(encoding="utf-8"))
    s = get_settings()
    ok = 0
    with SessionLocal() as db:
        graph = build_graph(
            retrieve_fn=lambda q: retrieve(db, q),
            generate_fn=generate_answer if with_answers else (lambda q, c, h: "(answer not generated)"),
            min_score=s.retrieval_min_score,
            translate_fn=translate_to_english,
        )
        for item in data["questions"]:
            out = graph.invoke({"message": item["question"], "history": []})
            hits = out.get("hits") or []
            want = item["expected_section"]
            if want == "HANDOFF":
                passed = bool(out.get("handed_off"))
            else:
                passed = not out.get("handed_off") and any(want in h.content for h in hits[:2])
            ok += passed
            print(f"{'PASS' if passed else 'FAIL'}  score={out.get('confidence') or 0:.2f}  "
                  f"handoff={bool(out.get('handed_off'))!s:5}  want={want}\n      {item['question']}")
            if with_answers and not out.get("handed_off"):
                print("      ->", out["answer"].replace("\n", " ")[:200])
    print(f"\n{ok}/{len(data['questions'])} passed (min score {s.retrieval_min_score}).")
    return 0 if ok == len(data["questions"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
