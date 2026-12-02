"""Outreach plan DRAFTS. The model only writes suggestions from numbers computed in SQL/Python.
It receives aggregate counts only (no names, phones or emails). Staff approve every plan."""
import json
import logging

from google import genai
from google.genai import types

from app.config import get_settings

log = logging.getLogger("viit.outreach")

SYSTEM_PROMPT = """You help an engineering college admissions office plan outreach.
You are given aggregate enquiry numbers (already calculated). Rules:
- Use ONLY the numbers given. Never invent figures, and do not do your own calculations.
- Write a short DRAFT plan: 1) what the data shows (3 bullets, quoting the given numbers),
  2) five concrete outreach actions, each tied to a region or source from the data,
  3) one thing to measure next month.
- Say plainly where data is thin. Do not promise admissions or seats.
- Plain text, no markdown tables. Under 350 words. This is a draft for staff approval."""


class OutreachUnavailable(RuntimeError):
    pass


def compact_summary(summary: dict) -> dict:
    """Keep the prompt small and free of anything personal."""
    return {
        "period_days": summary["days"],
        "totals": summary["totals"],
        "by_source": summary["by_source"][:8],
        "by_region": summary["by_region"][:10],
        "by_course": summary["by_course"][:8],
        "funnel": summary["funnel"],
        "handoff_reasons": summary["handoff_reasons"],
    }


def draft_plan(summary: dict) -> str:
    s = get_settings()
    if not s.google_api_key:
        raise OutreachUnavailable("GOOGLE_API_KEY is not set")
    client = genai.Client(
        api_key=s.google_api_key,
        http_options=types.HttpOptions(timeout=s.gemini_timeout_seconds * 2 * 1000),
    )
    prompt = "ENQUIRY NUMBERS:\n" + json.dumps(compact_summary(summary), default=str, indent=1)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT, temperature=0.4, max_output_tokens=900
    )
    last: Exception | None = None
    for model in s.chat_models:
        try:
            res = client.models.generate_content(model=model, contents=prompt, config=config)
            plan = (res.text or "").strip()
            if plan:
                return plan
        except Exception as e:
            log.warning("outreach draft with %s failed (%s)", model, type(e).__name__)
            last = e
    raise OutreachUnavailable(f"all models failed: {type(last).__name__ if last else 'empty'}")
