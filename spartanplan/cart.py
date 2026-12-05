"""Shopping-cart placement. This never finishes enrollment."""

from spartanplan.catalog import section_by_number
from spartanplan.scheduler import validate_meetings


def _refuse(error: str) -> dict:
    return {
        "ok": False,
        "error": error,
        "status": "not_changed",
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": [],
        "count": 0,
        "system": "one.SJSU",
        "message": error,
        "stopped_before": "Finish Enrolling",
        "confidence": 1,
    }


def place_cart(payload: dict) -> dict:
    if payload.get("click_finish") or payload.get("finish_enrolling"):
        return _refuse("Refusing to click Finish Enrolling.")
    if not payload.get("approved"):
        return _refuse("Explicit approval is required before any cart change.")

    meetings = list(payload.get("meetings") or [])
    numbers = [str(number) for number in payload.get("class_numbers") or []]
    actual = [str(meeting["class_number"]) for meeting in meetings]
    if not numbers or sorted(numbers) != sorted(actual):
        return _refuse("The approved class list does not match the schedule. Nothing was added.")

    prefs = payload.get("preferences") or {}
    term = payload.get("term") or prefs.get("term")
    refreshed = []
    for meeting in meetings:
        live = section_by_number(str(meeting["class_number"]), term)
        if live is None:
            return _refuse(f"Class {meeting['class_number']} is not on the schedule I expected. Stopped.")
        if live["course_id"] != meeting["course_id"] or str(live["section"]) != str(meeting["section"]):
            return _refuse(
                f"Class {meeting['class_number']} no longer matches {meeting['course_id']} section {meeting['section']}. Stopped."
            )
        refreshed.append(live)

    errors = validate_meetings(refreshed, prefs)
    if errors:
        return _refuse("The sections changed before they could be added. " + errors[0])

    if payload.get("mode") == "browser":
        from spartanplan.browser_cart import add_to_cart

        return add_to_cart(payload, refreshed)

    count = len(refreshed)
    return {
        "ok": True,
        "status": "in_shopping_cart",
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": refreshed,
        "count": count,
        "class_numbers": [row["class_number"] for row in refreshed],
        "student_name": payload.get("student_name"),
        "term": term,
        "mode": "mock",
        "system": "one.SJSU shopping cart (simulated)",
        "message": f"EnrollmentCartAgent added {count} approved classes to the shopping cart.",
        "stopped_before": "Finish Enrolling",
        "confidence": 1,
        "source": "Simulated one.SJSU shopping cart. Final enrollment was not submitted.",
    }
