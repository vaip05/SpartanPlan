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

log = logging.getLogger("spartanplan.llm")

INTENTS = {"remaining", "why", "monitor", "replace", "friday", "schedules", "approve", "cancel", "unknown"}


def api_key() -> str:
    return os.getenv("SPARTAN_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""


def _endpoint() -> tuple[str, str]:
    base = os.getenv("SPARTAN_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("SPARTAN_LLM_MODEL", "gpt-4o-mini")
    return base, model


def _complete(system: str, user: str) -> str | None:
    key = api_key()
    if not key:
        return None
    base, model = _endpoint()
    body = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
    ).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        log.warning("LLM request failed: %s", exc)
        return None
    try:
        return payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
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


def explain_schedule(schedule: dict, prefs: dict) -> str | None:
    meetings = [
        f"{row.get('course_id')} {row.get('component')} {row.get('section')} class {row.get('class_number')} "
        f"{', '.join(row.get('days') or [])} {row.get('start') or ''}-{row.get('end') or ''} {row.get('instructor')}"
        for row in schedule.get("meetings") or []
    ]
    reasons = "; ".join(schedule.get("reasons") or [])
    raw = _complete(
        "Explain in two short sentences why this SJSU schedule was recommended. "
        "Use only the facts given. Do not claim a class was enrolled.",
        f"Preferences: {json.dumps(prefs)}\nReasons: {reasons}\nMeetings:\n" + "\n".join(meetings),
    )
    if not raw:
        return None
    text = " ".join(raw.split())
    return text[:500] if text else None
