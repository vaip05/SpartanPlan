"""Shopping-cart placement. This never finishes enrollment."""

from spartanplan.catalog import section_by_number
from spartanplan.config import LIVE_CART_ENABLED
from spartanplan.execution import (
    build_execution_request,
    empty_summary,
    finalize_summary,
    outcome_row,
    summarize_message,
)
from spartanplan.scheduler import validate_meetings


def _refuse(error: str, request: dict | None = None) -> dict:
    request = request or {}
    summary = empty_summary()
    return {
        "ok": False,
        "error": error,
        "status": "not_changed",
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": [],
        "count": 0,
        "class_numbers": [],
        "semester": request.get("semester") or request.get("term"),
        "term": request.get("term"),
        "mode": request.get("mode") or "mock",
        "system": "one.SJSU / MySJSU",
        "message": error,
        "stopped_before": "Finish Enrolling",
        "confidence": 1,
        "summary": summary,
        "successful": [],
        "failed": [outcome_row(number, "failed", error) for number in request.get("class_numbers") or []],
        "skipped": [],
        "live_automation": False,
    }


def place_cart(payload: dict) -> dict:
    request = build_execution_request(payload)
    if payload.get("click_finish") or payload.get("finish_enrolling") or payload.get("allow_enroll"):
        return _refuse("Refusing to click Finish Enrolling or enroll classes.", request)
    if payload.get("allow_drop") or payload.get("allow_swap"):
        return _refuse("Refusing to drop or swap classes. Cart execution only adds approved sections.", request)
    if not request["approved"]:
        return _refuse("Explicit approval is required before any cart change.", request)

    meetings = list(request["meetings"])
    numbers = list(request["class_numbers"])
    actual = [str(meeting["class_number"]) for meeting in meetings]
    if not numbers or sorted(numbers) != sorted(actual):
        return _refuse("The approved class list does not match the schedule. Nothing was added.", request)

    prefs = request["preferences"]
    term = request["term"]
    refreshed = []
    for meeting in meetings:
        live = section_by_number(str(meeting["class_number"]), term)
        if live is None:
            return _refuse(f"Class {meeting['class_number']} is not on the schedule I expected. Stopped.", request)
        if live["course_id"] != meeting["course_id"] or str(live["section"]) != str(meeting["section"]):
            return _refuse(
                f"Class {meeting['class_number']} no longer matches {meeting['course_id']} section {meeting['section']}. Stopped.",
                request,
            )
        known_full = meeting.get("status") == "closed" or (
            meeting.get("seats_open") is not None
            and int(meeting.get("seats_open") or 0) == 0
            and meeting.get("status") != "open"
        )
        if live.get("status") != "open" and not known_full:
            return _refuse(f"Class {meeting['class_number']} is {live.get('status')}. Stopped.", request)
        refreshed.append(live)

    unique = []
    seen = set()
    for meeting in refreshed:
        number = str(meeting["class_number"])
        if number in seen:
            continue
        seen.add(number)
        unique.append(meeting)
    errors = validate_meetings(unique, prefs)
    if errors:
        return _refuse("The sections changed before they could be added. " + errors[0], request)

    request["live_automation"] = bool(request.get("live_automation") and LIVE_CART_ENABLED)
    if request["mode"] == "browser":
        from spartanplan.browser_cart import add_to_cart

        return add_to_cart(request, refreshed)

    return _mock_add(request, refreshed)


def _mock_add(request: dict, meetings: list[dict]) -> dict:
    successful = []
    failed = []
    skipped = []
    added_numbers: list[str] = []
    classes = []
    for meeting in meetings:
        number = str(meeting["class_number"])
        if number in added_numbers:
            skipped.append(outcome_row(number, "skipped", f"{number} is already in the cart (duplicate).", meeting))
            continue
        if meeting.get("status") and meeting["status"] != "open":
            failed.append(
                outcome_row(number, "failed", f"{meeting.get('course_id')} is {meeting['status']} and was not added.", meeting)
            )
            continue
        successful.append(outcome_row(number, "successful", "Added to the simulated shopping cart.", meeting))
        added_numbers.append(number)
        classes.append(meeting)

    summary = finalize_summary(successful, failed, skipped)
    # A finished cart attempt is a result, even when a section the student
    # already knew was full could not be added. Hard stops use _refuse.
    ok = True
    status = "in_shopping_cart" if successful and not failed else ("partial_cart" if successful else "not_changed")
    message = summarize_message(summary, "mock")
    return {
        "ok": ok,
        "status": status,
        "enrolled": False,
        "finish_enrolling_clicked": False,
        "classes": classes,
        "count": len(classes),
        "class_numbers": added_numbers,
        "student_name": request.get("student_name"),
        "semester": request.get("semester"),
        "term": request.get("term"),
        "mode": "mock",
        "system": "one.SJSU / MySJSU shopping cart (simulated)",
        "message": message,
        "stopped_before": "Finish Enrolling",
        "confidence": 1,
        "source": "Simulated MySJSU shopping cart. Final enrollment was not submitted.",
        "summary": summary,
        "successful": successful,
        "failed": failed,
        "skipped": skipped,
        "live_automation": False,
        "approval_verified": True,
    }
