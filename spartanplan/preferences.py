import re

DEFAULT_PREFERENCES = {
    "term": "Spring 2027",
    "units": 15,
    "earliest": "10:00",
    "latest": "21:00",
    "preferred_days": ["Mon", "Tue", "Wed", "Thu"],
    "friday_off": True,
    "max_campus_days": 4,
    "instruction_mode": "any",
    "preferred_professors": [],
    "priority": "graduation",
    "unit_flex": False,
}

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
PRIORITIES = {"graduation", "easier", "open_seats"}
MODES = {"any", "online", "in_person"}
TIME_RE = re.compile(r"^(\d{2}):(\d{2})$")


def to_minutes(value: str | None) -> int | None:
    if not value:
        return None
    match = TIME_RE.match(str(value))
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        return None
    return hours * 60 + minutes


def from_minutes(value: int) -> str:
    value = max(0, min(value, 23 * 60 + 59))
    return f"{value // 60:02d}:{value % 60:02d}"


def normalize_preferences(raw: dict | None) -> dict:
    raw = raw or {}
    prefs = dict(DEFAULT_PREFERENCES)
    for key in list(prefs) + ["term"]:
        if key in raw and raw[key] is not None:
            prefs[key] = raw[key]

    term = str(prefs.get("term") or "").strip()
    if not term:
        raise ValueError("Choose a semester.")
    prefs["term"] = term

    try:
        units = int(prefs["units"])
    except (TypeError, ValueError) as exc:
        raise ValueError("Units must be a whole number.") from exc
    if units < 1 or units > 21:
        raise ValueError("Ask for between 1 and 21 units.")
    prefs["units"] = units

    if to_minutes(str(prefs["earliest"])) is None or to_minutes(str(prefs["latest"])) is None:
        raise ValueError("Class times must look like 10:00.")
    prefs["earliest"] = f"{to_minutes(str(prefs['earliest'])) // 60:02d}:{to_minutes(str(prefs['earliest'])) % 60:02d}"
    prefs["latest"] = f"{to_minutes(str(prefs['latest'])) // 60:02d}:{to_minutes(str(prefs['latest'])) % 60:02d}"
    if to_minutes(prefs["earliest"]) >= to_minutes(prefs["latest"]):
        raise ValueError("The earliest class time has to be before the latest.")

    days = prefs.get("preferred_days") or []
    if isinstance(days, str):
        days = [part.strip() for part in days.split(",") if part.strip()]
    if any(day not in WEEKDAYS for day in days):
        raise ValueError("Days must be Mon, Tue, Wed, Thu, or Fri.")
    prefs["friday_off"] = bool(prefs.get("friday_off"))
    if prefs["friday_off"]:
        days = [day for day in (days or WEEKDAYS) if day != "Fri"]
    prefs["preferred_days"] = days

    mode = prefs.get("instruction_mode") or "any"
    if mode not in MODES:
        raise ValueError("Instruction mode must be any, online, or in_person.")
    prefs["instruction_mode"] = mode

    priority = prefs.get("priority") or "graduation"
    if priority not in PRIORITIES:
        raise ValueError("Priority must be graduation, easier, or open_seats.")
    prefs["priority"] = priority

    cap = prefs.get("max_campus_days")
    if cap in ("", None, "any"):
        prefs["max_campus_days"] = None
    else:
        try:
            cap = int(cap)
        except (TypeError, ValueError) as exc:
            raise ValueError("Maximum campus days must be a number.") from exc
        if cap < 0 or cap > 7:
            raise ValueError("Maximum campus days must be between 0 and 7.")
        prefs["max_campus_days"] = cap

    professors = prefs.get("preferred_professors") or []
    if isinstance(professors, str):
        professors = [part.strip() for part in professors.split(",") if part.strip()]
    prefs["preferred_professors"] = [str(name).strip() for name in professors if str(name).strip()]
    prefs["unit_flex"] = bool(prefs.get("unit_flex"))
    return prefs


def preference_summary(prefs: dict) -> str:
    days = prefs.get("preferred_days") or WEEKDAYS
    friday = "Fridays off" if prefs.get("friday_off") else "Fridays allowed"
    cap = prefs.get("max_campus_days")
    cap_text = "no campus-day cap" if cap is None else f"at most {cap} campus days"
    mode = {
        "any": "online or in person",
        "online": "online only",
        "in_person": "in person only",
    }[prefs.get("instruction_mode", "any")]
    professors = prefs.get("preferred_professors") or []
    professor_text = f", preferring {', '.join(professors)}" if professors else ""
    return (
        f"{prefs['term']}, {prefs['units']} units, nothing before {prefs['earliest']} "
        f"or after {prefs['latest']}, {friday}, {cap_text}, {mode}{professor_text}"
    )


def next_relaxation(prefs: dict) -> tuple[dict, str] | None:
    """Loosen exactly one constraint. Returns the new preferences and a short reason."""
    professors = prefs.get("preferred_professors") or []
    if professors:
        updated = dict(prefs)
        updated["preferred_professors"] = []
        return updated, "dropping preferred professors"

    cap = prefs.get("max_campus_days")
    if isinstance(cap, int) and cap < 6:
        updated = dict(prefs)
        updated["max_campus_days"] = cap + 1
        return updated, f"raising the campus-day cap from {cap} to {cap + 1}"

    if not prefs.get("unit_flex"):
        updated = dict(prefs)
        updated["unit_flex"] = True
        low = max(3, prefs["units"] - 12)
        high = min(18, prefs["units"] + 3)
        return updated, f"allowing {low} to {high} units instead of exactly {prefs['units']}"

    if prefs.get("instruction_mode") not in (None, "any"):
        updated = dict(prefs)
        updated["instruction_mode"] = "any"
        return updated, "allowing both online and in-person sections"

    days = list(prefs.get("preferred_days") or [])
    target = ["Mon", "Tue", "Wed", "Thu"] if prefs.get("friday_off") else list(WEEKDAYS)
    if days and set(days) != set(target):
        updated = dict(prefs)
        updated["preferred_days"] = target
        return updated, "allowing every weekday that still matches the Friday preference"

    latest = to_minutes(prefs.get("latest"))
    if latest is not None and latest < to_minutes("22:00"):
        updated = dict(prefs)
        updated["latest"] = from_minutes(min(22 * 60, latest + 60))
        return updated, f"moving the latest end time to {updated['latest']}"

    earliest = to_minutes(prefs.get("earliest"))
    if earliest is not None and earliest > to_minutes("08:00"):
        updated = dict(prefs)
        updated["earliest"] = from_minutes(max(8 * 60, earliest - 60))
        return updated, f"allowing classes that start at {updated['earliest']}"

    if prefs.get("friday_off"):
        updated = dict(prefs)
        updated["friday_off"] = False
        updated["preferred_days"] = list(WEEKDAYS)
        return updated, "allowing Friday classes"

    return None
