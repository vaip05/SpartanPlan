"""ASI:One text mapped onto the same actions as the web desk."""

import json
import re

from spartanplan.preferences import DEFAULT_PREFERENCES

_SEASON = r"(spring|summer|fall|winter)"
_TERM = re.compile(rf"\b{_SEASON}(?:\s+session)?\s+(20\d{{2}})\b")
_UNITS = re.compile(r"\b(\d{1,2})\s*units?\b")
_RANK = re.compile(r"\b(?:select|pick(?:ed)?|choos(?:e|en))\s+(?:rank\s+|schedule\s+)?(\d+)\b")
_APPROVE = {"yes", "approve", "approved", "add them", "add to cart", "confirm"}
_CANCEL = {"no", "stop", "cancel", "don't", "do not"}
_MONITOR = {"recheck", "recheck seats", "check seats"}


def _clean(text: str) -> str:
    cleaned = " ".join((text or "").lower().replace("’", "'").split())
    cleaned = re.sub(r"@\S+", " ", cleaned)
    return " ".join(cleaned.split())


def _preferences(cleaned: str) -> dict:
    prefs = dict(DEFAULT_PREFERENCES)
    prefs["preferred_days"] = list(DEFAULT_PREFERENCES["preferred_days"])
    match = _TERM.search(cleaned)
    if match:
        prefs["term"] = f"{match.group(1).title()} {match.group(2)}"
    units = _UNITS.search(cleaned)
    if units:
        prefs["units"] = int(units.group(1))
    return prefs


def _is_plan(cleaned: str) -> bool:
    if cleaned in {"demo", "plan", "plan demo", "run demo"}:
        return True
    if cleaned.startswith("plan demo") or cleaned.startswith("run demo"):
        return True
    return bool(re.match(rf"^plan\s+({_SEASON}|browser|mock)\b", cleaned))


def schedule_id_for_rank(schedules: list | None, rank: int) -> str | None:
    rows = list(schedules or [])
    for schedule in rows:
        if schedule.get("rank") == rank and schedule.get("id"):
            return schedule["id"]
    if 1 <= rank <= len(rows) and rows[rank - 1].get("id"):
        return rows[rank - 1]["id"]
    return None


def _selection(text: str) -> dict | None:
    raw = (text or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    if action == "approve":
        return {"type": "approve"}
    if action == "cancel":
        return {"type": "cancel"}
    if action != "select":
        return None
    try:
        rank = int(data.get("rank"))
    except (TypeError, ValueError):
        return None
    if rank < 1:
        return None
    return {"type": "select", "rank": rank}


def preferences_for(text: str) -> tuple[dict, str]:
    """Preferences and cart mode for a caption that may not be `plan demo`."""
    cleaned = _clean(text)
    mode = "mock" if re.search(r"\bmock\b", cleaned) else "browser"
    command = parse_chat_command(text)
    if command["type"] == "plan":
        return command["preferences"], command["mode"]
    return _preferences(cleaned), mode


def parse_chat_command(text: str) -> dict:
    """Turn one ASI:One message into a desk action.

    plan demo [Spring 2027] opens the sample plan in browser mode, the same
    default as the plan page. select 1 and approve continue that session.
    """
    raw = " ".join((text or "").split())
    selected = _selection(raw)
    if selected:
        return selected
    cleaned = _clean(raw)
    if not cleaned:
        return {"type": "welcome"}
    if _is_plan(cleaned):
        mode = "mock" if re.search(r"\bmock\b", cleaned) else "browser"
        return {"type": "plan", "preferences": _preferences(cleaned), "mode": mode}
    rank = _RANK.search(cleaned)
    if rank and not _is_plan(cleaned):
        return {"type": "select", "rank": int(rank.group(1))}
    if cleaned in _APPROVE or cleaned.startswith("approve"):
        return {"type": "approve"}
    if cleaned in _CANCEL:
        return {"type": "cancel"}
    if cleaned in _MONITOR:
        return {"type": "monitor"}
    return {"type": "message", "text": raw}
