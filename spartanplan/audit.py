"""Map parsed coursework onto the BS Computer Science requirement list."""

from spartanplan.catalog import COURSES, course_sort_key, get_course

PASSING = {"A", "A-", "B+", "B", "B-", "C+", "C", "C-", "CR", "P", "AP", "T", "TR", "S"}

# Concrete requirements only. The elective block is ambiguous on purpose.
REQUIREMENTS = [
    ("CS 46A", "preparation"),
    ("CS 46B", "preparation"),
    ("CS 47", "preparation"),
    ("CS 49J", "preparation"),
    ("MATH 30", "preparation"),
    ("MATH 31", "preparation"),
    ("MATH 32", "preparation"),
    ("MATH 42", "preparation"),
    ("PHYS 50", "preparation"),
    ("PHYS 51", "preparation"),
    ("ENGL 1A", "preparation"),
    ("ENGL 1B", "preparation"),
    ("CS 146", "major_core"),
    ("CS 147", "major_core"),
    ("CS 151", "major_core"),
    ("CS 149", "major_core"),
    ("CS 152", "major_core"),
    ("CS 154", "major_core"),
    ("CS 157A", "major_core"),
    ("CS 160", "major_core"),
    ("CS 100W", "writing"),
    ("MATH 161A", "major_support"),
]

ELECTIVE = {
    "requirement_id": "ud-elective",
    "name": "Upper-division CS electives",
    "units": 6,
    "options": ["CS 156", "CS 166", "CS 174", "CS 185C"],
    "detail": "Choose 6 units from CS 156, CS 166, CS 174, or CS 185C. Advisor approval may be required.",
    "confidence": 0.4,
    "source": "SpartanPlan CS requirement map",
}

PRIORITY = {"major_core": 1, "writing": 1, "major_support": 2, "preparation": 5, "ge": 6}


def passed(grade: str | None) -> bool:
    return bool(grade) and grade.upper() in PASSING


def _index(rows: list[dict]) -> dict[str, dict]:
    found = {}
    for row in rows or []:
        course_id = row.get("course_id")
        if course_id and course_id not in found:
            found[course_id] = row
    return found


def supported_major(major: str | None) -> bool:
    if not major:
        return False
    text = major.lower()
    return "computer science" in text


def audit_degree(payload: dict) -> dict:
    facts = payload.get("facts") or {}
    if not facts or not facts.get("ok", True):
        return {"ok": False, "error": "There is no readable coursework to audit.", "confidence": 0}

    major = facts.get("major")
    if facts.get("major_conflict") or not supported_major(major):
        detail = "The major is missing or is not the BS Computer Science map I have."
        if major and not supported_major(major):
            detail = f"I don't have a requirement map for {major}, so I didn't guess which courses remain."
        return {
            "ok": False,
            "error": detail,
            "confidence": 0.3,
            "student_name": facts.get("student_name"),
            "major": major,
            "satisfied": [],
            "remaining": [],
            "ambiguous": [],
            "unmapped": [],
            "disagreements": [],
        }

    completed = _index(list(facts.get("completed") or []) + list(facts.get("transfer") or []) + list(facts.get("ap_credits") or []))
    in_progress = _index(facts.get("in_progress") or [])
    satisfied = []
    remaining = []
    in_progress_reqs = []
    for course_id, category in REQUIREMENTS:
        course = get_course(course_id)
        if course is None:
            remaining.append(
                {
                    "requirement_id": course_id,
                    "course_id": course_id,
                    "title": course_id,
                    "units": None,
                    "category": category,
                    "confidence": 0.2,
                    "source": "requirement map",
                    "note": f"{course_id} is on the requirement list but not in the catalog. It was flagged instead of guessed.",
                    "catalog_missing": True,
                }
            )
            continue
        record = completed.get(course_id)
        active = in_progress.get(course_id)
        base = {
            "requirement_id": course_id,
            "course_id": course_id,
            "title": course["title"],
            "units": course["units"],
            "category": category,
            "priority": PRIORITY.get(category, 5),
            "prerequisites": list(course["prerequisites"]),
            "requires_lab": course["requires_lab"],
            "description": course["description"],
            "source": course["source"],
        }
        if record and passed(record.get("grade")):
            satisfied.append({**base, "grade": record.get("grade"), "term": record.get("term"), "evidence_source": record.get("source"), "confidence": 0.96})
        elif active:
            in_progress_reqs.append({**base, "grade": active.get("grade"), "term": active.get("term"), "evidence_source": active.get("source"), "confidence": 0.7})
        elif record:
            remaining.append({**base, "confidence": 0.9, "note": f"{course_id} is on the transcript with grade {record.get('grade')}, which does not satisfy the requirement."})
        else:
            remaining.append({**base, "confidence": 0.93})

    stated_ids = {row["course_id"] for row in facts.get("remaining_stated") or []}
    computed_ids = {row["course_id"] for row in remaining}
    disagreements = []
    if stated_ids:
        already_done = sorted(stated_ids & {row["course_id"] for row in satisfied}, key=course_sort_key)
        omitted = sorted(computed_ids - stated_ids, key=course_sort_key)
        if already_done:
            disagreements.append(
                {
                    "detail": f"The degree audit still lists {', '.join(already_done)}, but the transcript shows them as completed. I kept them satisfied.",
                    "confidence": 0.55,
                    "source": "degree audit compared with transcript",
                }
            )
        if omitted:
            disagreements.append(
                {
                    "detail": f"The requirement map still has {', '.join(omitted)}, which the uploaded audit did not list. They stay flagged rather than dropped.",
                    "confidence": 0.6,
                    "source": "SpartanPlan CS requirement map",
                }
            )

    known_ids = {course_id for course_id, _category in REQUIREMENTS}
    unmapped = []
    for row in list(facts.get("completed") or []) + list(facts.get("transfer") or []):
        if row["course_id"] not in known_ids:
            unmapped.append(
                {
                    "course_id": row["course_id"],
                    "title": row.get("title"),
                    "units": row.get("units"),
                    "grade": row.get("grade"),
                    "source": row.get("source"),
                    "note": "Not on the CS core list. Kept as other coursework, not applied to a guessed requirement.",
                }
            )

    ambiguous = []
    stated_ambiguous = facts.get("ambiguous_stated") or []
    if stated_ambiguous or True:
        detail = stated_ambiguous[0]["detail"] if stated_ambiguous else ELECTIVE["detail"]
        source = stated_ambiguous[0]["source"] if stated_ambiguous else ELECTIVE["source"]
        ambiguous.append({**ELECTIVE, "detail": detail, "source": source, "confidence": 0.42})

    satisfied.sort(key=lambda row: course_sort_key(row["course_id"]))
    remaining.sort(key=lambda row: course_sort_key(row["course_id"]))
    ge_known = bool(facts.get("ge_satisfied") or facts.get("ge_remaining") or facts.get("ge_in_progress"))
    confidence = 0.9 if not disagreements else 0.72
    if not ge_known:
        confidence = min(confidence, 0.6)

    return {
        "ok": True,
        "confidence": confidence,
        "student_name": facts.get("student_name"),
        "major": major,
        "catalog_year": facts.get("catalog_year"),
        "satisfied": satisfied,
        "in_progress": in_progress_reqs,
        "remaining": remaining,
        "ambiguous": ambiguous,
        "ge_satisfied": facts.get("ge_satisfied") or [],
        "ge_in_progress": facts.get("ge_in_progress") or [],
        "ge_remaining": facts.get("ge_remaining") or [],
        "ge_unknown": not ge_known,
        "unmapped": unmapped,
        "unmapped_count": len(unmapped),
        "disagreements": disagreements,
        "unclear": facts.get("unclear") or [],
        "roadmap": facts.get("roadmap") or [],
        "source": "SpartanPlan CS requirement map checked against the uploaded documents",
    }


def concrete_remaining_ids(audit: dict) -> list[str]:
    return [row["course_id"] for row in audit.get("remaining") or [] if row.get("course_id") in COURSES and not row.get("catalog_missing")]
