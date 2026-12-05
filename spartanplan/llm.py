"""Optional LLM for preference language and schedule explanations.

The planner still uses the structured preference fields and OR-Tools. When
SPARTAN_LLM_API_KEY or OPENAI_API_KEY is set, chat text can be turned into
those fields and the top schedule can be explained in a sentence. With no key,
the rule-based interpreter and the structured reasons are used.
"""

import json
import logging
import os
import urllib.error
import urllib.request

from dotenv import load_dotenv

log = logging.getLogger("spartanplan.llm")

INTENTS = {"remaining", "why", "monitor", "replace", "friday", "schedules", "approve", "cancel", "unknown"}
_failure: str | None = None


def last_failure() -> str | None:
    return _failure


def api_key() -> str:
    load_dotenv()
    return os.getenv("SPARTAN_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""


def _endpoint() -> tuple[str, str]:
    base = os.getenv("SPARTAN_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("SPARTAN_LLM_MODEL", "gpt-4o-mini")
    return base, model


def _complete(system: str, user: str) -> str | None:
    global _failure
    _failure = None
    key = api_key()
    if not key:
        _failure = "no_key"
        return None
    base, model = _endpoint()
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "max_tokens": 500,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
    ).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "SpartanPlan/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        if exc.code == 429 or "insufficient_quota" in detail or "credit_balance_exhausted" in detail:
            _failure = "quota"
        else:
            _failure = "http"
        log.warning("LLM request failed: HTTP %s", exc.code)
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        _failure = "network"
        log.warning("LLM request failed: %s", exc)
        return None
    try:
        message = payload["choices"][0]["message"]
        return message.get("content") or message.get("reasoning")
    except (KeyError, IndexError, TypeError, AttributeError):
        return None


def interpret_message(text: str) -> dict | None:
    raw = _complete(
        "You classify one student message for an SJSU course planner. "
        "Reply with JSON only: "
        '{"intent":"remaining|why|monitor|replace|friday|schedules|approve|cancel|unknown",'
        '"course":"CS 146 or null","preferences":{"earliest":"HH:MM or null","friday_off":true or null}}. '
        "Do not invent a course that was not named.",
        text,
    )
    if not raw:
        return None
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    intent = parsed.get("intent")
    if intent not in INTENTS or intent == "unknown":
        return None
    course = parsed.get("course")
    if course in (None, "null", ""):
        course = None
    preferences = parsed.get("preferences") if isinstance(parsed.get("preferences"), dict) else {}
    return {"intent": intent, "course": course, "preferences": preferences}


def answer_question(question: str, context: dict) -> str | None:
    """Answer a free-form student question from the current plan.

    Returns None when no model key is configured or the request fails.
    """
    raw = _complete(
        "You are SpartanPlan, talking with one SJSU student about their course plan. "
        "Answer the question they actually asked, in a few plain sentences. "
        "If you mention more than one schedule, use the same markdown tables the planner uses, "
        "with a blank line between schedules. Do not run the courses together in one paragraph. "
        "Use the session facts. If a fact is not there, say you don't have it. "
        "Do not invent class numbers, seats, or grades. "
        "Never say the student is enrolled. Never say Finish Enrolling was clicked. "
        "Never ask for a password. "
        "Planning, choosing a schedule, and the shopping cart still happen through the planner: "
        "plan demo, select 1, and approve.",
        "Session:\n" + json.dumps(context, default=str) + "\n\nQuestion: " + question,
    )
    if not raw:
        return None
    text = raw.replace("\r\n", "\n").strip()
    if len(text) <= 4000:
        return text or None
    cut = text.rfind("\n\n", 0, 4000)
    if cut < 500:
        cut = text.rfind("\n", 0, 4000)
    if cut < 500:
        cut = 4000
    return text[:cut].rstrip()


def explain_schedule(schedule: dict, prefs: dict) -> str | None:
    meetings = [
        f"{row.get('course_id')} {row.get('component')} {row.get('section')} class {row.get('class_number')} "
        f"{', '.join(row.get('days') or [])} {row.get('start') or ''}-{row.get('end') or ''} {row.get('instructor')}"
        for row in schedule.get("meetings") or []
    ]
    reasons = "; ".join(schedule.get("reasons") or [])
    raw = _complete(
        "Explain in one short sentence why this SJSU schedule was recommended. "
        "Use only the facts given. Do not claim a class was enrolled.",
        f"Preferences: {json.dumps(prefs)}\nReasons: {reasons}\nMeetings:\n" + "\n".join(meetings),
    )
    if not raw:
        return None
    text = " ".join(raw.split())
    return text[:500] if text else None
