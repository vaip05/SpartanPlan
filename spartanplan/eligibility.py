"""Check whether completed coursework satisfies catalog prerequisites."""

from spartanplan.audit import passed
from spartanplan.catalog import course_sort_key, get_course


def _rejection(course_id: str, missing: list[str]) -> str:
    ordered = sorted(missing, key=course_sort_key)
    if len(ordered) == 1:
        need, verb = ordered[0], "was"
    elif len(ordered) == 2:
        need, verb = f"{ordered[0]} and {ordered[1]}", "were"
    else:
        need, verb = f"{', '.join(ordered[:-1])}, and {ordered[-1]}", "were"
    return f"PrerequisiteCheckerAgent rejected {course_id} because {need} {verb} not found."


def check_prerequisites(payload: dict) -> dict:
    courses = payload.get("courses") or []
    completed_rows = payload.get("completed") or []
    in_progress_rows = payload.get("in_progress") or []
    completed = {}
    for row in completed_rows:
        course_id = row.get("course_id")
        if course_id and passed(row.get("grade")):
            completed[course_id] = row
    in_progress = {row.get("course_id") for row in in_progress_rows if row.get("course_id")}

    eligible = []
    rejected = []
    for course in courses:
        if course.get("missing_from_catalog"):
            rejected.append(
                {
                    "course_id": course.get("course_id"),
                    "title": course.get("title"),
                    "missing": [],
                    "reason": f"{course.get('course_id')} is not in the catalog, so it was left out.",
                    "confidence": 0.3,
                    "source": course.get("source"),
                }
            )
            continue
        course_id = course["course_id"]
        catalog = get_course(course_id) or course
        missing = [req for req in catalog.get("prerequisites") or [] if req not in completed]
        in_progress_missing = [req for req in missing if req in in_progress]
        still_missing = [req for req in missing if req not in in_progress]
        if still_missing or in_progress_missing:
            # In-progress coursework is not treated as finished.
            missing_all = still_missing + in_progress_missing
            rejected.append(
                {
                    "course_id": course_id,
                    "title": catalog.get("title") or course.get("title"),
                    "missing": missing_all,
                    "in_progress_prereqs": in_progress_missing,
                    "reason": _rejection(course_id, missing_all),
                    "confidence": 0.97,
                    "source": catalog.get("source"),
                }
            )
            continue
        evidence = []
        for req in catalog.get("prerequisites") or []:
            row = completed[req]
            evidence.append(f"{req} completed with {row.get('grade')} ({row.get('source')})")
        if not evidence:
            evidence.append("Catalog lists no prerequisites.")
        eligible.append(
            {
                "course_id": course_id,
                "title": catalog.get("title"),
                "units": catalog.get("units"),
                "category": catalog.get("category") or course.get("category"),
                "priority": course.get("priority", 3),
                "requires_lab": bool(catalog.get("requires_lab")),
                "prerequisites": list(catalog.get("prerequisites") or []),
                "description": catalog.get("description"),
                "confidence": 0.97,
                "evidence": "; ".join(evidence),
                "source": catalog.get("source"),
            }
        )

    eligible.sort(key=lambda row: course_sort_key(row["course_id"]))
    rejected.sort(key=lambda row: course_sort_key(row["course_id"]))
    return {
        "ok": True,
        "confidence": 0.96 if courses else 0.4,
        "eligible": eligible,
        "rejected": rejected,
        "source": "Catalog prerequisites compared with completed grades",
    }
