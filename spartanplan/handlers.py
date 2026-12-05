"""Specialist work the agents call. The coordinator decides which task runs."""

from spartanplan.audit import audit_degree
from spartanplan.cart import place_cart
from spartanplan.catalog import search_courses, section_by_number, sections_for
from spartanplan.documents import read_documents
from spartanplan.eligibility import check_prerequisites
from spartanplan.scheduler import plan_schedules, rank_schedules, repair_schedule


def search_sections(payload: dict) -> dict:
    term = payload.get("term") or "Spring 2027"
    course_ids = payload.get("course_ids") or []
    rows = sections_for(term, course_ids)
    source = rows[0]["source"] if rows else "SJSU class schedule"
    return {
        "ok": True,
        "term": term,
        "sections": rows,
        "count": len(rows),
        "confidence": 0.99 if rows else 0.4,
        "source": source,
    }


def verify_sections(payload: dict) -> dict:
    term = payload.get("term") or "Spring 2027"
    closed = []
    missing = []
    open_rows = []
    for number in payload.get("class_numbers") or []:
        row = section_by_number(str(number), term)
        if row is None:
            missing.append({"class_number": str(number), "course_id": None, "section": None, "status": "missing"})
            continue
        summary = {
            "class_number": row["class_number"],
            "course_id": row["course_id"],
            "section": row["section"],
            "status": row["status"],
            "instructor": row["instructor"],
        }
        if row["status"] != "open":
            closed.append(summary)
        else:
            open_rows.append(summary)
    return {
        "ok": True,
        "closed": closed,
        "missing": missing,
        "open": open_rows,
        "confidence": 0.99,
        "source": "Fresh demo schedule snapshot",
    }


def _is_full(row: dict | None) -> bool:
    if not row:
        return False
    if row.get("status") in {"closed", "waitlist"}:
        return True
    seats = row.get("seats_open")
    return seats is not None and int(seats or 0) == 0


def monitor(payload: dict) -> dict:
    term = payload.get("term") or "Spring 2027"
    changes = []
    full = []
    for meeting in payload.get("meetings") or []:
        live = section_by_number(str(meeting["class_number"]), term)
        if live is None:
            changes.append(
                {
                    "class_number": str(meeting["class_number"]),
                    "course_id": meeting.get("course_id"),
                    "section": meeting.get("section"),
                    "change": "missing",
                    "detail": f"{meeting.get('course_id')} class {meeting['class_number']} is no longer on the schedule.",
                }
            )
            continue
        if _is_full(live):
            full.append(
                {
                    "class_number": str(live["class_number"]),
                    "course_id": live.get("course_id") or meeting.get("course_id"),
                    "section": live.get("section") or meeting.get("section"),
                }
            )
        already_full = _is_full(meeting)
        if live["status"] != "open" and not already_full:
            changes.append(
                {
                    "class_number": live["class_number"],
                    "course_id": live["course_id"],
                    "section": live["section"],
                    "change": live["status"],
                    "detail": f"{live['course_id']} section {live['section']} is now {live['status']}.",
                }
            )
        elif live.get("instructor") != meeting.get("instructor"):
            changes.append(
                {
                    "class_number": live["class_number"],
                    "course_id": live["course_id"],
                    "section": live["section"],
                    "change": "instructor",
                    "detail": f"{live['course_id']} section {live['section']} instructor changed from {meeting.get('instructor')} to {live['instructor']}.",
                }
            )
        elif live.get("days") != meeting.get("days") or live.get("start") != meeting.get("start"):
            changes.append(
                {
                    "class_number": live["class_number"],
                    "course_id": live["course_id"],
                    "section": live["section"],
                    "change": "time",
                    "detail": f"{live['course_id']} section {live['section']} changed meeting time.",
                }
            )
    if changes:
        message = "Changed: " + " ".join(change["detail"] for change in changes)
    elif full:
        message = "Full: " + ", ".join(
            f"{row.get('course_id')} section {row.get('section')}" for row in full
        )
    else:
        message = "No changes."
    return {
        "ok": True,
        "changes": changes,
        "full": full,
        "message": message,
        "confidence": 0.95,
        "source": "Demo schedule compared with the classes in your cart",
    }


def catalog_search(payload: dict) -> dict:
    term = payload.get("term") or "Spring 2027"
    courses = search_courses(payload.get("course_ids") or [], term)
    real = [course for course in courses if not course.get("missing_from_catalog")]
    return {
        "ok": True,
        "courses": courses,
        "count": len(real),
        "confidence": 0.99 if real else 0.3,
        "source": real[0]["source"] if real else "SpartanPlan demo catalog",
    }


TASKS = {
    "document_read": read_documents,
    "degree_audit": audit_degree,
    "catalog_search": catalog_search,
    "search_sections": search_sections,
    "verify_sections": verify_sections,
    "check_prereqs": check_prerequisites,
    "plan_schedules": plan_schedules,
    "repair_schedule": repair_schedule,
    "rank_schedules": rank_schedules,
    "place_cart": place_cart,
    "monitor": monitor,
}


def handle_task(task: str, payload: dict | None) -> dict:
    func = TASKS.get(task)
    if func is None:
        return {"ok": False, "error": f"Unknown task {task}.", "confidence": 0}
    try:
        result = func(payload or {})
    except Exception as exc:
        return {"ok": False, "error": str(exc), "confidence": 0}
    if "ok" not in result:
        result["ok"] = True
    return result

