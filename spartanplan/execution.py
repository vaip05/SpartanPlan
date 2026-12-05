"""Structured shopping-cart execution messages.

These helpers shape the payload the coordinator sends to EnrollmentCartAgent
(the MySJSU shopping-cart execution agent) and the summary it returns.
Credentials and cookies are never included.
"""

from __future__ import annotations


def build_execution_request(payload: dict) -> dict:
    """Normalize an approved cart-execution request.

    Required fields after normalize: semester, class_numbers, approved,
    meetings, mode. Never includes credentials.
    """
    prefs = payload.get("preferences") or {}
    term = payload.get("term") or payload.get("semester") or prefs.get("term") or "Spring 2027"
    numbers = [str(number) for number in payload.get("class_numbers") or []]
    return {
        "semester": term,
        "term": term,
        "class_numbers": numbers,
        "approved": bool(payload.get("approved")),
        "approval_verified": bool(payload.get("approved")),
        "schedule_id": payload.get("schedule_id"),
        "meetings": list(payload.get("meetings") or []),
        "mode": payload.get("mode") or "mock",
        "live_automation": bool(payload.get("live_automation")),
        "student_name": payload.get("student_name"),
        "preferences": prefs,
        "click_finish": False,
        "finish_enrolling": False,
        "allow_enroll": False,
        "allow_drop": False,
        "allow_swap": False,
        "replacement_requires_approval": True,
    }


def empty_summary() -> dict:
    return {
        "successful": [],
        "failed": [],
        "skipped": [],
        "successful_count": 0,
        "failed_count": 0,
        "skipped_count": 0,
    }


def outcome_row(class_number: str, status: str, reason: str, meeting: dict | None = None) -> dict:
    row = {
        "class_number": str(class_number),
        "status": status,
        "reason": reason,
    }
    if meeting:
        row["course_id"] = meeting.get("course_id")
        row["section"] = meeting.get("section")
        row["component"] = meeting.get("component")
    return row


def finalize_summary(successful: list[dict], failed: list[dict], skipped: list[dict]) -> dict:
    return {
        "successful": successful,
        "failed": failed,
        "skipped": skipped,
        "successful_count": len(successful),
        "failed_count": len(failed),
        "skipped_count": len(skipped),
    }


def summarize_message(summary: dict, mode: str) -> str:
    ok_n = summary.get("successful_count", 0)
    fail_n = summary.get("failed_count", 0)
    skip_n = summary.get("skipped_count", 0)
    return (
        f"EnrollmentCartAgent ({mode}) finished cart execution: "
        f"{ok_n} successful, {fail_n} failed, {skip_n} skipped."
    )
