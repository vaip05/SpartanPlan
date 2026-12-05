import re

COURSE_RE = re.compile(r"\b([A-Za-z]{2,5})\s*(\d+[A-Za-z]?)\b")


def extract_course(text: str) -> str | None:
    match = COURSE_RE.search(text or "")
    if not match:
        return None
    return f"{match.group(1).upper()} {match.group(2).upper()}"


def interpret(text: str) -> dict:
    cleaned = " ".join((text or "").lower().replace("’", "'").split())
    cleaned = re.sub(r"@\S+", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    course = extract_course(text or "")
    if any(phrase in cleaned for phrase in ("still need", "what classes", "what's left", "what is left", "remaining requirement", "do i need")):
        return {"intent": "remaining", "course": course}
    why_words = (
        "reject",
        "rejected",
        "not eligible",
        "couldn't take",
        "could not take",
        "left out",
        "left off",
        "not enrolled",
        "not enroll",
        "aren't enrolled",
        "not on",
        "missing",
        "dropped",
        "can't take",
        "cannot take",
    )
    if "why" in cleaned and (course or any(word in cleaned for word in why_words)):
        return {"intent": "why", "course": course}
    if any(phrase in cleaned for phrase in ("fill up", "filled up", "fill", "filled", "closed", "still open", "change")):
        return {"intent": "monitor", "course": course}
    if any(phrase in cleaned for phrase in ("replacement", "replace", "instead of", "another section", "swap")):
        return {"intent": "replace", "course": course}
    if "friday" in cleaned:
        return {"intent": "friday", "course": course}
    if cleaned in {"options", "schedules", "show schedules", "show the schedules", "show schedule", "show options", "the options"}:
        return {"intent": "schedules", "course": course}
    if "option" in cleaned and any(word in cleaned for word in ("show", "see", "list", "what", "my")):
        return {"intent": "schedules", "course": course}
    if "schedule" in cleaned and any(
        word in cleaned
        for word in (
            "show",
            "see",
            "list",
            "display",
            "generate",
            "build",
            "make",
            "create",
            "give",
            "what is",
            "what's",
            "my schedule",
            "for this",
        )
    ):
        return {"intent": "schedules", "course": course}
    if cleaned in {"yes", "approve", "approved", "add them", "add to cart", "confirm"}:
        return {"intent": "approve", "course": course}
    if cleaned in {"no", "stop", "cancel", "don't", "do not"}:
        return {"intent": "cancel", "course": course}
    return {"intent": "unknown", "course": course}
