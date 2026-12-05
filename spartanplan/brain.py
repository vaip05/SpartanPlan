"""Coordinator decisions.

This is not a fixed pipeline. Each event updates the session and returns at
most one specialist call, or a question for the student.
"""

import copy
from datetime import datetime, timezone
from uuid import uuid4

from spartanplan.config import LIVE_CART_ENABLED
from spartanplan.intents import interpret
from spartanplan.preferences import next_relaxation, normalize_preferences

AGENT_FOR = {
    "document_read": "DocumentReaderAgent",
    "degree_audit": "DegreeAuditAgent",
    "catalog_search": "CatalogSearchAgent",
    "search_sections": "CurrentClassSearchAgent",
    "verify_sections": "CurrentClassSearchAgent",
    "check_prereqs": "PrerequisiteCheckerAgent",
    "plan_schedules": "SchedulePlannerAgent",
    "repair_schedule": "SchedulePlannerAgent",
    "rank_schedules": "ScheduleRankingAgent",
    "place_cart": "EnrollmentCartAgent",
    "monitor": "MonitoringAgent",
}


def new_session(session_id: str | None = None) -> dict:
    now = _now()
    return {
        "id": session_id or str(uuid4()),
        "created_at": now,
        "updated_at": now,
        "phase": "intake",
        "mode": "mock",
        "documents": [],
        "preferences": None,
        "document_facts": None,
        "audit": None,
        "catalog": None,
        "sections": None,
        "eligibility": None,
        "raw_schedules": [],
        "schedules": [],
        "selected_schedule_id": None,
        "confirmation": None,
        "explicit_approval": None,
        "cart": None,
        "monitor": None,
        "timeline": [],
        "relaxations": [],
        "rejections": [],
        "routes": [],
        "pending_task": None,
        "pending_request": None,
        "retries": {},
        "error": None,
        "student_name": None,
        "major": None,
        "last_answer": None,
        "chat": [],
        "repair_course": None,
        "chat_user": None,
        "chat_cursor": 0,
        "inbox": [],
    }


def public_state(state: dict) -> dict:
    data = copy.deepcopy(state)
    for key in ("pending_since", "chat_user", "retries", "raw_schedules", "sections", "inbox"):
        data.pop(key, None)
    for document in data.get("documents") or []:
        if "text" in document:
            document["text_chars"] = len(document.get("text") or "")
            document.pop("text", None)
        document.pop("b64", None)
    return data


def selected_schedule(state: dict) -> dict | None:
    wanted = state.get("selected_schedule_id")
    for schedule in state.get("schedules") or []:
        if schedule.get("id") == wanted:
            return schedule
    return None


def build_payload(state: dict, action: dict) -> dict:
    task = action["task"]
    prefs = state.get("preferences") or {}
    term = prefs.get("term") or "Spring 2027"
    facts = state.get("document_facts") or {}
    if task == "document_read":
        return {"documents": state.get("documents") or []}
    if task == "degree_audit":
        return {"facts": facts}
    if task == "catalog_search":
        return {"course_ids": [row["course_id"] for row in (state.get("audit") or {}).get("remaining") or []], "term": term}
    if task == "search_sections":
        courses = [course["course_id"] for course in (state.get("catalog") or {}).get("courses") or [] if not course.get("missing_from_catalog")]
        return {"course_ids": courses, "term": term}
    if task == "check_prereqs":
        audit_rows = {row["course_id"]: row for row in (state.get("audit") or {}).get("remaining") or []}
        courses = []
        for course in (state.get("catalog") or {}).get("courses") or []:
            if course.get("missing_from_catalog"):
                courses.append(course)
                continue
            extra = audit_rows.get(course["course_id"], {})
            courses.append({**course, "priority": extra.get("priority", 3), "category": extra.get("category") or course.get("category")})
        return {
            "courses": courses,
            "completed": list(facts.get("completed") or []) + list(facts.get("transfer") or []) + list(facts.get("ap_credits") or []),
            "in_progress": facts.get("in_progress") or [],
        }
    if task == "plan_schedules":
        return {
            "courses": (state.get("eligibility") or {}).get("eligible") or [],
            "sections": (state.get("sections") or {}).get("sections") or [],
            "preferences": prefs,
        }
    if task == "rank_schedules":
        return {"schedules": state.get("raw_schedules") or [], "preferences": prefs}
    if task == "verify_sections":
        return {"class_numbers": (state.get("confirmation") or {}).get("class_numbers") or [], "term": term}
    if task == "place_cart":
        approval = state.get("explicit_approval") or {}
        schedule = selected_schedule(state)
        return {
            "approved": bool(approval.get("confirmed")),
            "approval_verified": bool(approval.get("confirmed")),
            "click_finish": False,
            "finish_enrolling": False,
            "allow_enroll": False,
            "allow_drop": False,
            "allow_swap": False,
            "class_numbers": approval.get("class_numbers") or [],
            "meetings": schedule["meetings"] if schedule else [],
            "mode": state.get("mode") or "mock",
            "live_automation": LIVE_CART_ENABLED and (state.get("mode") == "browser"),
            "schedule_id": state.get("selected_schedule_id"),
            "semester": term,
            "term": term,
            "student_name": state.get("student_name"),
            "preferences": prefs,
            "replacement_requires_approval": True,
        }
    if task == "monitor":
        schedule = selected_schedule(state)
        if schedule and schedule.get("meetings"):
            meetings = schedule["meetings"]
        elif state.get("confirmation"):
            meetings = state["confirmation"].get("classes") or []
        else:
            meetings = (state.get("cart") or {}).get("classes") or []
        return {"meetings": meetings, "term": term}
    if task == "repair_schedule":
        schedule = selected_schedule(state)
        return {
            "course_id": state.get("repair_course"),
            "meetings": schedule["meetings"] if schedule else [],
            "preferences": prefs,
            "term": term,
        }
    return {}


def reduce(state: dict, event: dict) -> list[dict]:
    state["updated_at"] = _now()
    if state.get("pending_task") and event.get("type") in {"user", "select", "approve", "monitor_request"}:
        state.setdefault("inbox", []).append(event)
        _say(state, "CoordinatorAgent", "Still working. Request saved.", "working")
        return []

    actions = _apply(state, event)
    if state.get("pending_task"):
        return actions
    inbox = state.get("inbox") or []
    if inbox:
        nxt = inbox.pop(0)
        state["inbox"] = inbox
        return actions + reduce(state, nxt)
    return actions


def _apply(state: dict, event: dict) -> list[dict]:
    kind = event.get("type")
    if kind == "start":
        return _start(state, event)
    if kind == "result":
        return _result(state, event)
    if kind == "timeout":
        return _timeout(state)
    if kind == "select":
        return _select(state, event.get("schedule_id"))
    if kind == "approve":
        return _approve(state, event)
    if kind == "monitor_request":
        _say(state, "CoordinatorAgent", event.get("reason") or "Rechecking your classes.")
        return [_call(state, "monitor")]
    if kind == "user":
        return _user(state, event.get("text") or "")
    _say(state, "CoordinatorAgent", "Didn't get that.", "warn")
    return []


def _start(state: dict, event: dict) -> list[dict]:
    documents = event.get("documents") if event.get("documents") is not None else state.get("documents") or []
    raw_prefs = event.get("preferences") if event.get("preferences") is not None else state.get("preferences") or {}
    mode = event.get("mode") or state.get("mode") or "mock"
    state["documents"] = documents
    state["mode"] = mode if mode in {"mock", "browser"} else "mock"
    if not documents:
        state["phase"] = "intake"
        _say(state, "CoordinatorAgent", "Upload an audit, transcript, transfer report, or roadmap.")
        return []
    try:
        prefs = normalize_preferences(raw_prefs)
    except ValueError as exc:
        state["phase"] = "intake"
        state["error"] = str(exc)
        _say(state, "CoordinatorAgent", str(exc), "warn")
        return []
    state["preferences"] = prefs
    state["error"] = None
    state["relaxations"] = []
    state["rejections"] = []
    state["schedules"] = []
    state["cart"] = None
    state["explicit_approval"] = None
    state["selected_schedule_id"] = None
    state["confirmation"] = None
    _say(state, "CoordinatorAgent", f"Planning {prefs['term']}, {prefs['units']} units.")
    if state["mode"] == "browser":
        _say(
            state,
            "CoordinatorAgent",
            "MySJSU opens after you approve. You log in. Finish Enrolling is never clicked.",
            "warn",
        )
    state["phase"] = "reading"
    _say(state, "DocumentReaderAgent", f"Reading {len(documents)} file{'s' if len(documents) != 1 else ''}.", "working")
    return [_call(state, "document_read")]


def _result(state: dict, event: dict) -> list[dict]:
    task = event.get("task")
    if state.get("pending_task") and task != state.get("pending_task"):
        return []
    state["pending_task"] = None
    state["retries"].pop(task, None)
    payload = event.get("payload") or {}
    if not event.get("ok", True):
        return _failed(state, task, event.get("error") or payload.get("error") or "The specialist failed.")
    if task == "document_read":
        return _after_documents(state, payload)
    if task == "degree_audit":
        return _after_audit(state, payload)
    if task == "catalog_search":
        return _after_catalog(state, payload)
    if task == "search_sections":
        return _after_sections(state, payload)
    if task == "check_prereqs":
        return _after_prereqs(state, payload)
    if task == "plan_schedules":
        return _after_plan(state, payload)
    if task == "rank_schedules":
        return _after_rank(state, payload)
    if task == "verify_sections":
        return _after_verify(state, payload)
    if task == "repair_schedule":
        return _after_repair(state, payload)
    if task == "place_cart":
        return _after_cart(state, payload)
    if task == "monitor":
        return _after_monitor(state, payload)
    _say(state, "CoordinatorAgent", f"Unexpected result from {task}.", "error")
    state["phase"] = "blocked"
    return []


def _failed(state: dict, task: str, error: str) -> list[dict]:
    agent = AGENT_FOR.get(task, "CoordinatorAgent")
    if task == "document_read":
        state["phase"] = "blocked"
        state["error"] = error
        _say(state, agent, error, "error")
        _say(state, "CoordinatorAgent", "Upload a clearer transcript or audit.", "warn")
        return []
    if task == "degree_audit":
        state["phase"] = "blocked"
        state["error"] = error
        _say(state, agent, error, "warn")
        return []
    if task in {"place_cart", "repair_schedule"}:
        state["explicit_approval"] = None
        state["phase"] = "confirm" if state.get("confirmation") else "blocked"
        state["error"] = error
        _say(state, agent, error, "error")
        _say(state, "CoordinatorAgent", "Cart unchanged. Nothing enrolled.", "warn")
        return []
    tries = state["retries"].get(task, 0) + 1
    state["retries"][task] = tries
    if tries <= 2:
        _say(state, agent, f"Failed ({error}). Retrying.", "warn")
        return [_call(state, task)]
    state["phase"] = "blocked"
    state["error"] = error
    _say(state, agent, f"Failed again: {error}", "error")
    return []


def _timeout(state: dict) -> list[dict]:
    task = state.get("pending_task")
    if not task:
        return []
    agent = AGENT_FOR[task]
    tries = state["retries"].get(task, 0) + 1
    state["retries"][task] = tries
    if tries <= 2:
        _say(state, agent, "Timed out. Retrying.", "warn")
        return [_call(state, task)]
    state["pending_task"] = None
    state["phase"] = "blocked"
    state["error"] = f"{agent} timed out."
    _say(state, agent, "Timed out. Cart unchanged.", "error")
    return []


def _after_documents(state: dict, facts: dict) -> list[dict]:
    state["document_facts"] = facts
    state["student_name"] = facts.get("student_name")
    state["major"] = facts.get("major")
    sources = facts.get("sources") or []
    for item in facts.get("unreadable") or []:
        _say(state, "DocumentReaderAgent", f"Couldn't read {item['name']}. {item['reason']}", "warn", 0.2, [item["name"]])
    if not facts.get("ok"):
        state["phase"] = "blocked"
        state["error"] = facts.get("error")
        _say(state, "DocumentReaderAgent", facts.get("error") or "Unreadable files.", "error", facts.get("confidence"), sources)
        _say(state, "CoordinatorAgent", "Upload a clearer file. Stopped before the audit.", "warn")
        return []
    count = facts.get("cs_completed_count") or 0
    noun = "course" if count == 1 else "courses"
    _say(
        state,
        "DocumentReaderAgent",
        f"DocumentReaderAgent found {count} completed CS {noun}.",
        "done",
        facts.get("confidence"),
        sources,
    )
    if facts.get("ap_credits"):
        names = ", ".join(row["course_id"] for row in facts["ap_credits"])
        _say(state, "DocumentReaderAgent", f"AP credit: {names}.", "done", facts.get("confidence"), sources)
    if facts.get("in_progress"):
        names = ", ".join(row["course_id"] for row in facts["in_progress"])
        _say(state, "DocumentReaderAgent", f"In progress, not counted: {names}.", "done", 0.9, sources)
    for item in facts.get("unclear") or []:
        _say(
            state,
            "DocumentReaderAgent",
            f"Unclear, not applied: {item.get('detail')}",
            "warn",
            0.4,
            [item.get("source")] if item.get("source") else sources,
        )
    state["phase"] = "auditing"
    _say(state, "DegreeAuditAgent", "Auditing requirements.", "working")
    return [_call(state, "degree_audit")]


def _after_audit(state: dict, audit: dict) -> list[dict]:
    state["audit"] = audit
    if not audit.get("ok", True):
        return _failed(state, "degree_audit", audit.get("error") or "The audit could not be completed.")
    remaining = audit.get("remaining") or []
    _say(
        state,
        "DegreeAuditAgent",
        f"{len(audit.get('satisfied') or [])} done, {len(remaining)} open.",
        "done",
        audit.get("confidence"),
        [audit.get("source")] if audit.get("source") else [],
    )
    for item in audit.get("ambiguous") or []:
        _say(
            state,
            "DegreeAuditAgent",
            f"Ambiguous, left out: {item['name']}. {item['detail']}",
            "warn",
            item.get("confidence"),
            [item.get("source")] if item.get("source") else [],
        )
    for item in audit.get("disagreements") or []:
        _say(state, "DegreeAuditAgent", item["detail"], "warn", item.get("confidence"), [item.get("source")] if item.get("source") else [])
    if audit.get("ge_unknown"):
        _say(state, "DegreeAuditAgent", "GE wasn't on the documents.", "warn", 0.4)
    elif audit.get("ge_remaining"):
        _say(state, "DegreeAuditAgent", f"GE open: {', '.join(audit['ge_remaining'])}.", "done", 0.8)
    if audit.get("unmapped_count"):
        _say(
            state,
            "DegreeAuditAgent",
            f"{audit['unmapped_count']} courses aren't on the CS core.",
            "done",
            0.85,
        )
    if not remaining:
        state["phase"] = "blocked"
        _say(state, "CoordinatorAgent", "Nothing left to schedule.", "warn")
        return []
    state["phase"] = "catalog"
    _say(state, "CatalogSearchAgent", "Searching the catalog.", "working")
    return [_call(state, "catalog_search")]


def _after_catalog(state: dict, payload: dict) -> list[dict]:
    state["catalog"] = payload
    count = payload.get("count") or 0
    _say(
        state,
        "CatalogSearchAgent",
        f"CatalogSearchAgent found {count} courses satisfying your remaining requirements.",
        "done",
        payload.get("confidence"),
        [payload.get("source")] if payload.get("source") else [],
    )
    missing = [course.get("course_id") for course in payload.get("courses") or [] if course.get("missing_from_catalog")]
    for course_id in missing:
        _say(state, "CatalogSearchAgent", f"No catalog entry for {course_id}.", "warn", 0.3)
    if count == 0:
        state["phase"] = "blocked"
        _say(state, "CoordinatorAgent", "Nothing in the catalog to schedule.", "warn")
        return []
    state["phase"] = "sections"
    term = (state.get("preferences") or {}).get("term")
    _say(state, "CurrentClassSearchAgent", f"Searching {term}.", "working")
    return [_call(state, "search_sections")]


def _after_sections(state: dict, payload: dict) -> list[dict]:
    state["sections"] = payload
    _say(
        state,
        "CurrentClassSearchAgent",
        f"{payload.get('count', 0)} sections for {payload.get('term')}.",
        "done",
        payload.get("confidence"),
        [payload.get("source")] if payload.get("source") else [],
    )
    state["phase"] = "prerequisites"
    _say(state, "PrerequisiteCheckerAgent", "Checking prerequisites.", "working")
    return [_call(state, "check_prereqs")]


def _after_prereqs(state: dict, payload: dict) -> list[dict]:
    state["eligibility"] = payload
    state["rejections"] = payload.get("rejected") or []
    cleared = [row["course_id"] for row in payload.get("eligible") or []]
    if cleared:
        _say(
            state,
            "PrerequisiteCheckerAgent",
            f"Cleared {_english(cleared)}.",
            "done",
            payload.get("confidence"),
            [payload.get("source")] if payload.get("source") else [],
        )
    for row in payload.get("rejected") or []:
        _say(state, "PrerequisiteCheckerAgent", row["reason"], "warn", row.get("confidence"), [row.get("source")] if row.get("source") else [])
    roadmap = (state.get("document_facts") or {}).get("roadmap") or []
    stretch = [row["course_id"] for row in roadmap if row.get("kind") == "stretch"]
    rejected_ids = {row["course_id"] for row in payload.get("rejected") or []}
    blocked_stretch = [course_id for course_id in stretch if course_id in rejected_ids]
    if blocked_stretch:
        _say(
            state,
            "CoordinatorAgent",
            f"Stretch courses left out: {_english(blocked_stretch)}. Prerequisites missing.",
            "warn",
        )
    if not cleared:
        state["phase"] = "blocked"
        _say(state, "CoordinatorAgent", "Nothing eligible this term.", "warn")
        return []
    state["phase"] = "planning"
    _say(state, "SchedulePlannerAgent", "Building schedules.", "working")
    return [_call(state, "plan_schedules")]


def _after_plan(state: dict, payload: dict) -> list[dict]:
    schedules = payload.get("schedules") or []
    if payload.get("skip_summary"):
        _say(state, "SchedulePlannerAgent", payload["skip_summary"], "done", payload.get("confidence"))
    for note in payload.get("notes") or []:
        if note != payload.get("skip_summary"):
            _say(state, "SchedulePlannerAgent", note, "done", payload.get("confidence"))
    if not schedules:
        relaxed = next_relaxation(state.get("preferences") or {})
        if relaxed and len(state.get("relaxations") or []) < 8:
            updated, description = relaxed
            state["preferences"] = updated
            state["relaxations"].append(description)
            blocker = (payload.get("blockers") or ["No valid schedule fit the current preferences."])[0]
            _say(
                state,
                "CoordinatorAgent",
                f"No schedule fit. {blocker} Relaxing: {description}.",
                "warn",
            )
            state["phase"] = "planning"
            return [_call(state, "plan_schedules")]
        state["phase"] = "blocked"
        detail = " ".join(payload.get("blockers") or []) or "No valid schedule exists under these constraints."
        _say(state, "SchedulePlannerAgent", detail, "error", payload.get("confidence"))
        _say(state, "CoordinatorAgent", "Stopped. Change a constraint and plan again.", "warn")
        return []
    state["raw_schedules"] = schedules
    how = " with Google OR-Tools" if payload.get("solver") == "ortools" else ""
    _say(
        state,
        "SchedulePlannerAgent",
        f"{len(schedules)} schedules{how}.",
        "done",
        payload.get("confidence"),
    )
    state["phase"] = "ranking"
    _say(state, "ScheduleRankingAgent", "Ranking schedules.", "working")
    return [_call(state, "rank_schedules")]


def _after_rank(state: dict, payload: dict) -> list[dict]:
    state["schedules"] = payload.get("schedules") or []
    count = len(state["schedules"])
    if not count:
        state["phase"] = "blocked"
        _say(state, "ScheduleRankingAgent", "Nothing to rank.", "error")
        return []
    first = state["schedules"][0]
    _say(
        state,
        "ScheduleRankingAgent",
        f"ScheduleRankingAgent ranked {count} schedules.",
        "done",
        payload.get("confidence"),
        [payload.get("source")] if payload.get("source") else [],
    )
    if state.get("relaxations"):
        _say(state, "CoordinatorAgent", "Relaxed: " + "; ".join(state["relaxations"]) + ".", "warn")
    explanation = _explain_top(state)
    if explanation:
        state["schedules"][0]["explanation"] = explanation
        _say(state, "ScheduleRankingAgent", explanation, "done")
    state["phase"] = "review"
    _say(state, "CoordinatorAgent", "Pick a schedule. You'll confirm before anything hits the cart.")
    return []


def _known_full(meeting: dict) -> bool:
    """True when the student already approved a section that had no open seats."""
    if meeting.get("status") == "closed":
        return True
    seats = meeting.get("seats_open")
    return seats is not None and int(seats or 0) == 0 and meeting.get("status") != "open"


def _after_verify(state: dict, payload: dict) -> list[dict]:
    acknowledged = {
        str(row.get("class_number"))
        for row in (state.get("confirmation") or {}).get("classes") or []
        if _known_full(row)
    }
    missing = list(payload.get("missing") or [])
    newly_closed = [
        row for row in (payload.get("closed") or []) if str(row.get("class_number")) not in acknowledged
    ]
    problems = newly_closed + missing
    if problems:
        problem = problems[0]
        course_id = problem.get("course_id") or "that class"
        section = problem.get("section") or problem.get("class_number")
        status = problem.get("status") or "unavailable"
        state["repair_course"] = problem.get("course_id")
        state["explicit_approval"] = None
        state["phase"] = "confirm"
        _say(
            state,
            "CurrentClassSearchAgent",
            f"{course_id} {section} is {status}. Nothing added.",
            "warn",
            payload.get("confidence"),
        )
        if problem.get("course_id"):
            _say(state, "CoordinatorAgent", f"Finding a replacement for {problem['course_id']}.")
            return [_call(state, "repair_schedule")]
        state["phase"] = "blocked"
        return []
    noted = [row for row in (payload.get("closed") or []) if str(row.get("class_number")) in acknowledged]
    if noted:
        names = ", ".join(
            f"{row.get('course_id') or 'class'} {row.get('class_number')}" for row in noted
        )
        _say(
            state,
            "CurrentClassSearchAgent",
            f"Kept {names} with 0 seats.",
            "warn",
            payload.get("confidence"),
        )
    else:
        _say(state, "CurrentClassSearchAgent", "Approved sections still open.", "done", payload.get("confidence"))
    state["phase"] = "carting"
    _say(
        state,
        "EnrollmentCartAgent",
        "Adding approved classes.",
        "working",
    )
    return [_call(state, "place_cart")]


def _after_repair(state: dict, payload: dict) -> list[dict]:
    schedules = payload.get("schedules") or []
    if not schedules:
        state["explicit_approval"] = None
        _say(state, "SchedulePlannerAgent", payload.get("error") or "No replacement fit.", "warn", payload.get("confidence"))
        return []
    schedule = schedules[0]
    others = [item for item in state.get("schedules") or [] if item.get("id") != schedule["id"]]
    state["schedules"] = [schedule] + others
    state["selected_schedule_id"] = schedule["id"]
    state["confirmation"] = _confirmation(schedule)
    state["explicit_approval"] = None
    state["phase"] = "confirm"
    course_id = payload.get("replaced_course") or state.get("repair_course")
    _say(
        state,
        "SchedulePlannerAgent",
        f"Replacement for {course_id}. Approve the new list.",
        "done",
        payload.get("confidence"),
    )
    _describe_confirmation(state)
    return []


def _after_cart(state: dict, payload: dict) -> list[dict]:
    if payload.get("enrolled") or payload.get("finish_enrolling_clicked"):
        state["phase"] = "blocked"
        state["error"] = "Enrollment was reported. Stopped."
        _say(state, "CoordinatorAgent", state["error"], "error")
        return []
    state["cart"] = payload
    state["explicit_approval"] = None
    state["phase"] = "monitoring"
    state["error"] = None
    detail = payload.get("message") or "Cart updated."
    _say(
        state,
        "EnrollmentCartAgent",
        detail,
        "done",
        payload.get("confidence"),
        [payload.get("source")] if payload.get("source") else [],
    )
    _say(state, "EnrollmentCartAgent", "Finish Enrolling was not clicked.", "warn", 1)
    _say(state, "MonitoringAgent", "Watching sections.", "working")
    return [_call(state, "monitor")]


def _full_answer(full: list[dict]) -> str:
    names = []
    for row in full:
        course = row.get("course_id") or "A class"
        section = row.get("section")
        names.append(f"{course} section {section}" if section else course)
    if len(names) == 1:
        return f"Yes. {names[0]} is full."
    return f"Yes. {_english(names)} are full."


def _after_monitor(state: dict, payload: dict) -> list[dict]:
    first_look = state.get("monitor") is None and bool(state.get("cart"))
    state["monitor"] = payload
    state["phase"] = "monitoring"
    changes = payload.get("changes") or []
    message = payload.get("message") or "Monitoring check finished."
    full = payload.get("full") or []
    if not changes:
        if first_look:
            message = "Courses added to shopping cart! Let me know how else I can help"
        elif full:
            message = _full_answer(full)
        else:
            message = "No. None of your classes filled up. They're still the same."
    _say(state, "MonitoringAgent", message, "done" if not changes else "warn", payload.get("confidence"))
    if changes and changes[0].get("course_id") and state.get("cart"):
        state["repair_course"] = changes[0]["course_id"]
        _say(
            state,
            "CoordinatorAgent",
            f"Replacement for {changes[0]['course_id']}. Cart stays until you approve.",
        )
        return [_call(state, "repair_schedule")]
    return []


def _select(state: dict, schedule_id: str | None) -> list[dict]:
    match = next((schedule for schedule in state.get("schedules") or [] if schedule.get("id") == schedule_id), None)
    if match is None:
        _say(state, "CoordinatorAgent", "Unknown schedule.", "warn")
        return []
    state["selected_schedule_id"] = match["id"]
    state["confirmation"] = _confirmation(match)
    state["explicit_approval"] = None
    state["phase"] = "confirm"
    _say(state, "CoordinatorAgent", f"Selected \"{match.get('title')}\". Nothing added yet.")
    _describe_confirmation(state)
    return []


def _approve(state: dict, event: dict) -> list[dict]:
    if not event.get("confirmed"):
        state["explicit_approval"] = None
        _say(state, "CoordinatorAgent", "Not approved. Cart unchanged.", "warn")
        return []
    if state.get("phase") != "confirm" or not state.get("confirmation"):
        _say(state, "CoordinatorAgent", "Select a schedule first.", "warn")
        return []
    expected = [str(number) for number in state["confirmation"].get("class_numbers") or []]
    provided = [str(number) for number in event.get("class_numbers") or []]
    if not expected or sorted(provided) != sorted(expected):
        state["explicit_approval"] = None
        _say(state, "CoordinatorAgent", "That list doesn't match. Stopped.", "error")
        return []
    mode = event.get("mode")
    if mode in {"mock", "browser"}:
        state["mode"] = mode
    state["explicit_approval"] = {
        "confirmed": True,
        "class_numbers": expected,
        "schedule_id": state.get("selected_schedule_id"),
    }
    state["phase"] = "carting"
    _say(state, "CoordinatorAgent", "Approved. Rechecking classes first.")
    _say(state, "CurrentClassSearchAgent", "Rechecking class numbers.", "working")
    return [_call(state, "verify_sections")]


def _user(state: dict, text: str) -> list[dict]:
    question = " ".join((text or "").split())
    state.setdefault("chat", []).append({"role": "student", "text": question})
    if question:
        _say(state, "You", question, "user")
    if not question:
        return _reply(state, "Ask what's left, why a course was dropped, or for a swap.")
    intent = _interpret(state, question)
    kind = intent["intent"]
    if kind == "remaining":
        return _reply(state, _remaining_answer(state))
    if kind == "why":
        return _reply(state, _why_answer(state, intent.get("course")))
    if kind == "friday":
        return _friday(state)
    if kind == "schedules":
        return _reply(state, _schedule_answer(state))
    if kind == "replace":
        return _replace(state, intent.get("course"))
    if kind == "monitor":
        if "potential" in question.lower():
            from spartanplan.chat_voice import potential_filled_question

            if not state.get("schedules"):
                return _reply(state, "I don't have schedules yet. Say plan demo and I'll check.")
            return _reply(state, potential_filled_question(state.get("schedules")))
        if not (state.get("cart") or state.get("confirmation")):
            return _reply(state, "No classes selected yet.")
        _say(state, "CoordinatorAgent", "Rechecking your classes.")
        return [_call(state, "monitor")]
    if kind == "approve":
        if state.get("phase") != "confirm" or not state.get("confirmation"):
            return _reply(state, "Nothing to approve.")
        return _approve(state, {"confirmed": True, "class_numbers": state["confirmation"]["class_numbers"]})
    if kind == "cancel":
        state["explicit_approval"] = None
        if state.get("phase") == "confirm":
            state["phase"] = "review"
        return _reply(state, "Okay. Nothing added.")
    from spartanplan.llm import answer_question, last_failure

    answer = answer_question(question, _chat_context(state))
    if answer:
        return _reply(state, answer)
    if last_failure() == "quota":
        return _reply(
            state,
            "Your OpenAI key is set, but that account has no credits left. "
            "Add credits at platform.openai.com and ask again.",
        )
    if last_failure() == "no_key":
        return _reply(state, "I can answer that once an LLM key is set. Add SPARTAN_LLM_API_KEY to .env and ask again.")
    return _reply(state, "The model didn't answer just now. Ask me again.")


def _chat_context(state: dict) -> dict:
    prefs = state.get("preferences") or {}
    audit = state.get("audit") or {}
    schedules = []
    for schedule in (state.get("schedules") or [])[:3]:
        meetings = []
        for meeting in schedule.get("meetings") or []:
            meetings.append(
                {
                    "course": meeting.get("course_id"),
                    "section": meeting.get("section"),
                    "class_number": meeting.get("class_number"),
                    "days": meeting.get("days"),
                    "start": meeting.get("start"),
                    "end": meeting.get("end"),
                    "instructor": meeting.get("instructor"),
                    "seats_open": meeting.get("seats_open"),
                    "status": meeting.get("status"),
                }
            )
        schedules.append(
            {
                "rank": schedule.get("rank"),
                "title": schedule.get("title"),
                "units": schedule.get("units"),
                "friday_off": schedule.get("friday_off"),
                "meetings": meetings,
            }
        )
    prior = []
    for turn in (state.get("chat") or [])[-6:]:
        prior.append({"role": turn.get("role"), "text": turn.get("text")})
    return {
        "student": state.get("student_name"),
        "major": state.get("major"),
        "phase": state.get("phase"),
        "term": prefs.get("term"),
        "preferences": {
            "units": prefs.get("units"),
            "earliest": prefs.get("earliest"),
            "latest": prefs.get("latest"),
            "days": prefs.get("preferred_days"),
            "friday_off": prefs.get("friday_off"),
            "priority": prefs.get("priority"),
        },
        "remaining": [
            {"course": row.get("course_id"), "title": row.get("title")}
            for row in (audit.get("remaining") or [])
        ],
        "not_ready": [
            {"course": row.get("course_id"), "missing": row.get("missing"), "title": row.get("title")}
            for row in (state.get("rejections") or [])
        ],
        "ge_open": audit.get("ge_remaining") or [],
        "schedules": schedules,
        "selected_schedule_id": state.get("selected_schedule_id"),
        "cart_classes": (state.get("cart") or {}).get("class_numbers") or [],
        "recent_chat": prior,
    }


def _interpret(state: dict, question: str) -> dict:
    return interpret(question)


def _explain_top(state: dict) -> str | None:
    from spartanplan.llm import explain_schedule

    schedules = state.get("schedules") or []
    if not schedules:
        return None
    return explain_schedule(schedules[0], state.get("preferences") or {})


def _schedule_answer(state: dict) -> str:
    from spartanplan.chat_voice import format_plan_reply, format_schedule_options

    if state.get("schedules"):
        return format_plan_reply(state)
    term = (state.get("preferences") or {}).get("term")
    return format_schedule_options([], term)


def _friday(state: dict) -> list[dict]:
    schedules = list(state.get("schedules") or [])
    matches = [schedule for schedule in schedules if schedule.get("friday_off")]
    if matches:
        if len(matches) == len(schedules):
            if len(matches) == 1:
                answer = "Yes. Friday is off on this schedule."
            else:
                answer = f"Yes. Friday is off on all {len(matches)} schedules."
        else:
            names = []
            for schedule in matches:
                rank = schedule.get("rank")
                title = schedule.get("title")
                if rank and title:
                    names.append(f"rank {rank}, {title}")
                elif rank:
                    names.append(f"rank {rank}")
                else:
                    names.append(title or "one of them")
            answer = f"Yes. Friday is off on {_english(names)}."
        return _reply(state, answer)
    if state.get("eligibility"):
        prefs = dict(state.get("preferences") or {})
        prefs["friday_off"] = True
        prefs["preferred_days"] = [day for day in (prefs.get("preferred_days") or []) if day != "Fri"]
        state["preferences"] = prefs
        _say(state, "CoordinatorAgent", "None of these keep Friday free, so I'm building a new set.")
        state["phase"] = "planning"
        return [_call(state, "plan_schedules")]
    return _reply(state, "Plan a term first, and I'll check Friday for you.")


def _replace(state: dict, course_id: str | None) -> list[dict]:
    if not course_id:
        return _reply(state, "Name the course. Example: replacement for CS 146.")
    schedule = selected_schedule(state)
    if schedule is None:
        return _reply(state, "Select a schedule first.")
    if course_id not in (schedule.get("courses") or []) and course_id not in {meeting["course_id"] for meeting in schedule.get("meetings") or []}:
        return _reply(state, f"{course_id} isn't on the selected schedule.")
    state["repair_course"] = course_id
    state["explicit_approval"] = None
    _say(state, "CoordinatorAgent", f"Finding a replacement for {course_id}.")
    return [_call(state, "repair_schedule")]


def _course_bullet(row: dict) -> str:
    course_id = row.get("course_id") or "Course"
    title = row.get("title")
    if title:
        return f"- **{course_id}** — {title}"
    return f"- **{course_id}**"


def _needs_phrase(missing: list[str]) -> str:
    names = [name for name in missing if name]
    if not names:
        return "a prerequisite is missing"
    if len(names) == 1:
        return f"needs {names[0]} first"
    if len(names) == 2:
        return f"needs {names[0]} and {names[1]} first"
    return "needs " + ", ".join(names[:-1]) + f", and {names[-1]} first"


def _remaining_answer(state: dict) -> str:
    audit = state.get("audit")
    if not audit:
        return "No audit yet. Upload your documents."
    remaining = list(audit.get("remaining") or [])
    rejected = {row["course_id"]: row for row in state.get("rejections") or []}
    ready = [row for row in remaining if row.get("course_id") not in rejected]
    blocked = [row for row in remaining if row.get("course_id") in rejected]
    blocks = ["Here's what's left."]
    if ready:
        blocks.append("You can take these:\n" + "\n".join(_course_bullet(row) for row in ready))
    elif not blocked:
        blocks.append("No concrete courses left.")
    if blocked:
        lines = []
        for row in blocked:
            reason = rejected.get(row.get("course_id")) or {}
            lines.append(f"{_course_bullet(row)}. {_needs_phrase(reason.get('missing') or []).capitalize()}.")
        blocks.append("Not yet. A prerequisite is still missing:\n" + "\n".join(lines))
    if audit.get("ambiguous"):
        details = " ".join(item["detail"] for item in audit["ambiguous"])
        blocks.append("Flagged, not scheduled:\n" + details)
    if audit.get("ge_remaining"):
        areas = list(audit["ge_remaining"])
        if len(areas) == 1:
            listed = areas[0]
        elif len(areas) == 2:
            listed = f"{areas[0]} and {areas[1]}"
        else:
            listed = ", ".join(areas[:-1]) + f", and {areas[-1]}"
        blocks.append(f"General education still open: {listed}.")
    return "\n\n".join(blocks)


def _why_answer(state: dict, course_id: str | None) -> str:
    rejections = state.get("rejections") or []
    if not rejections:
        return "No rejections."
    if course_id:
        match = next((row for row in rejections if row["course_id"] == course_id), None)
        if match:
            title = match.get("title")
            name = f"{course_id}, {title}," if title else course_id
            if match.get("missing"):
                return f"{name} has to wait. It {_needs_phrase(match['missing'])}."
            reason = match["reason"].replace("PrerequisiteCheckerAgent rejected ", "")
            return f"{name} has to wait. {reason[0].upper() + reason[1:] if reason else ''}"
        cleared = (state.get("eligibility") or {}).get("eligible") or []
        if any(row["course_id"] == course_id for row in cleared):
            evidence = next(row["evidence"] for row in cleared if row["course_id"] == course_id)
            return f"{course_id} was cleared. {evidence}"
        return f"No rejection for {course_id}."
    return " ".join(row["reason"] for row in rejections)


def _reply(state: dict, text: str) -> list[dict]:
    state["last_answer"] = text
    state.setdefault("chat", []).append({"role": "coordinator", "text": text})
    _say(state, "CoordinatorAgent", text)
    return []


def _confirmation(schedule: dict) -> dict:
    classes = []
    for meeting in schedule.get("meetings") or []:
        classes.append(
            {
                "class_number": str(meeting["class_number"]),
                "course_id": meeting["course_id"],
                "title": meeting.get("title"),
                "section": meeting.get("section"),
                "component": meeting.get("component"),
                "days": meeting.get("days") or [],
                "start": meeting.get("start"),
                "end": meeting.get("end"),
                "instructor": meeting.get("instructor"),
                "location": meeting.get("location"),
                "mode": meeting.get("mode"),
                "units": meeting.get("units"),
                "status": meeting.get("status"),
                "seats_open": meeting.get("seats_open"),
            }
        )
    return {
        "schedule_id": schedule.get("id"),
        "title": schedule.get("title"),
        "units": schedule.get("units"),
        "class_numbers": [row["class_number"] for row in classes],
        "classes": classes,
    }


def _describe_confirmation(state: dict) -> None:
    confirmation = state.get("confirmation") or {}
    rows = [
        [row["course_id"], row["section"], row["class_number"], _when(row), row.get("instructor")]
        for row in confirmation.get("classes") or []
    ]
    table = _markdown_table(["Course", "Sec", "Class", "When", "Instructor"], rows)
    _say(state, "CoordinatorAgent", f"Approve these.\n\n{table}", "warn")


def _markdown_cell(value) -> str:
    return " ".join(str(value or "—").split()).replace("|", "/")


def _markdown_table(headers: list[str], rows: list[list]) -> str:
    head = "| " + " | ".join(_markdown_cell(cell) for cell in headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(_markdown_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join([head, rule, *body])


def _when(row: dict) -> str:
    days = row.get("days") or []
    if not days and row.get("mode") == "online":
        return "online, no set time"
    day_text = ", ".join(days) if days else "unscheduled"
    if row.get("start") and row.get("end"):
        return f"{day_text} {row['start']}-{row['end']}"
    return day_text


def _call(state: dict, task: str) -> dict:
    state["pending_task"] = task
    state.setdefault("routes", []).append(task)
    return {"type": "call", "task": task, "agent": AGENT_FOR[task]}


def _say(state: dict, agent: str, text: str, status: str = "done", confidence: float | None = None, sources: list | None = None) -> None:
    state.setdefault("timeline", []).append(
        {
            "id": len(state.get("timeline") or []) + 1,
            "agent": agent,
            "text": text,
            "status": status,
            "confidence": confidence,
            "sources": [source for source in (sources or []) if source],
            "ts": _now(),
        }
    )


def _english(items: list[str]) -> str:
    items = list(items)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
