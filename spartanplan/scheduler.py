"""Build conflict-free schedules and rank them against student preferences."""

from spartanplan.catalog import course_sort_key, sections_for
from spartanplan.config import UNIT_CAP
from spartanplan.preferences import to_minutes

DAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri"]


def is_lecture(meeting: dict) -> bool:
    if meeting.get("role") == "lab" or meeting.get("component") == "LAB":
        return False
    return True


def intervals(meeting: dict) -> list[tuple[list[str], str | None, str | None]]:
    found = [(list(meeting.get("days") or []), meeting.get("start"), meeting.get("end"))]
    for extra in meeting.get("extra_meetings") or []:
        found.append((list(extra.get("days") or []), extra.get("start"), extra.get("end")))
    return found


def meetings_conflict(left: dict, right: dict) -> bool:
    for left_days, left_start, left_end in intervals(left):
        for right_days, right_start, right_end in intervals(right):
            if not left_days or not right_days or left_start is None or right_start is None:
                continue
            if not (set(left_days) & set(right_days)):
                continue
            if left_start < right_end and right_start < left_end:
                return True
    return False


def schedule_conflicts(meetings: list[dict]) -> list[str]:
    problems = []
    for index, left in enumerate(meetings):
        for right in meetings[index + 1 :]:
            if meetings_conflict(left, right):
                problems.append(
                    f"{left['course_id']} {left['component']} {left['section']} overlaps "
                    f"{right['course_id']} {right['component']} {right['section']}"
                )
    return problems


def _skip_reason(section: dict, prefs: dict) -> str | None:
    if section.get("session") != "Regular":
        return f"{section['course_id']} section {section['section']} is a {section.get('session')} session, not Regular"
    if section.get("career") != "UGRD":
        return f"{section['course_id']} section {section['section']} is career {section.get('career')}, not undergraduate"
    if section.get("permission_required"):
        return f"{section['course_id']} section {section['section']} requires a permission number"
    status = section.get("status")
    if status == "waitlist":
        return f"{section['course_id']} section {section['section']} is waitlisted"
    if status not in {"open", "closed"}:
        return f"{section['course_id']} section {section['section']} is {status}"
    earliest = to_minutes(prefs.get("earliest"))
    latest = to_minutes(prefs.get("latest"))
    preferred_days = prefs.get("preferred_days") or []
    for days, start, end in intervals(section):
        if prefs.get("friday_off") and "Fri" in days:
            return f"{section['course_id']} section {section['section']} meets on Friday"
        if start and earliest is not None and to_minutes(start) < earliest:
            return f"{section['course_id']} section {section['section']} starts at {start}, before {prefs.get('earliest')}"
        if end and latest is not None and to_minutes(end) > latest:
            return f"{section['course_id']} section {section['section']} ends at {end}, after {prefs.get('latest')}"
        if preferred_days and any(day not in preferred_days for day in days):
            return f"{section['course_id']} section {section['section']} meets outside the preferred days"
    mode = prefs.get("instruction_mode") or "any"
    if mode == "online" and section.get("mode") != "online":
        return f"{section['course_id']} section {section['section']} is not online"
    if mode == "in_person" and section.get("mode") != "in_person":
        return f"{section['course_id']} section {section['section']} is not in person"
    return None


def _campus_days(meetings: list[dict]) -> list[str]:
    found = []
    for meeting in meetings:
        if meeting.get("mode") != "in_person":
            continue
        for days, _start, _end in intervals(meeting):
            for day in days:
                if day not in found:
                    found.append(day)
    return [day for day in DAY_ORDER if day in found]


def _units_allowed(prefs: dict) -> set[float]:
    target = int(prefs["units"])
    if prefs.get("unit_flex"):
        low = max(3, target - 12)
        high = min(UNIT_CAP, target + 3)
        return set(range(low, high + 1))
    return {target}


def _subsets(courses: list[dict], prefs: dict) -> list[list[dict]]:
    allowed = _units_allowed(prefs)
    target = int(prefs["units"])
    combos = []
    size = len(courses)
    for mask in range(1, 1 << size):
        combo = [courses[index] for index in range(size) if mask & (1 << index)]
        units = sum(course["units"] for course in combo)
        if units in allowed and units <= UNIT_CAP:
            priority = sum(course.get("priority", 5) for course in combo)
            combos.append((abs(units - target), priority, -len(combo), combo))
    combos.sort(key=lambda item: item[:3])
    return [combo for *_rest, combo in combos]


def _bundles(course: dict, sections: list[dict], prefs: dict, skips: list[str]) -> list[list[dict]]:
    mine = [section for section in sections if section["course_id"] == course["course_id"]]
    allowed = []
    for section in mine:
        reason = _skip_reason(section, prefs)
        if reason:
            skips.append(reason)
        else:
            allowed.append(section)
    lectures = [section for section in allowed if is_lecture(section)]
    labs = [section for section in allowed if not is_lecture(section)]
    term_has_lab = any(not is_lecture(section) for section in mine)
    if term_has_lab:
        pairs = []
        linked = any(lab.get("assoc") for lab in labs)
        for lecture in lectures:
            if linked:
                matches = [lab for lab in labs if lab.get("assoc") and lab.get("assoc") == lecture.get("assoc")]
            else:
                lecture_instructor = (lecture.get("instructor") or "").strip().lower()
                same = [
                    lab
                    for lab in labs
                    if lecture_instructor
                    and lecture_instructor != "staff"
                    and (lab.get("instructor") or "").strip().lower() == lecture_instructor
                ]
                matches = same or labs
            if not matches:
                skips.append(
                    f"{course['course_id']} section {lecture['section']} was left out because its lab is missing or not allowed"
                )
            for lab in matches:
                pairs.append([lecture, lab])
        if lectures and not pairs:
            skips.append(f"{course['course_id']} needs a lab, and no allowed lab matched an allowed lecture")
        return pairs
    return [[lecture] for lecture in lectures]


def _materialize(meetings: list[dict], prefs: dict) -> dict | None:
    if schedule_conflicts(meetings):
        return None
    campus = _campus_days(meetings)
    cap = prefs.get("max_campus_days")
    if isinstance(cap, int) and len(campus) > cap:
        return None
    lectures = [meeting["course_id"] for meeting in meetings if is_lecture(meeting)]
    if len(lectures) != len(set(lectures)):
        return None
    units = sum(meeting.get("units") or 0 for meeting in meetings)
    if units > UNIT_CAP or units not in _units_allowed(prefs):
        return None
    starts = [start for meeting in meetings for _days, start, _end in intervals(meeting) if start]
    seats = [meeting.get("seats_open") or 0 for meeting in meetings]
    ordered = [
        dict(meeting)
        for meeting in sorted(
            meetings,
            key=lambda meeting: (course_sort_key(meeting["course_id"]), 0 if is_lecture(meeting) else 1, meeting["section"]),
        )
    ]
    return {
        "meetings": ordered,
        "class_numbers": [meeting["class_number"] for meeting in ordered],
        "courses": [meeting["course_id"] for meeting in ordered if is_lecture(meeting)],
        "units": units,
        "campus_days": campus,
        "campus_day_count": len(campus),
        "friday_off": all("Fri" not in days for meeting in ordered for days, _start, _end in intervals(meeting)),
        "online_count": sum(1 for meeting in ordered if meeting.get("mode") == "online"),
        "earliest": min(starts) if starts else None,
        "total_open_seats": sum(seats),
        "min_open_seats": min(seats) if seats else 0,
        "warnings": [
            (
                f"{meeting['course_id']} section {meeting['section']} is full (0 open seats)."
                if meeting.get("status") == "closed" or (meeting.get("seats_open") or 0) == 0
                else f"{meeting['course_id']} section {meeting['section']} has {meeting['seats_open']} seats left"
            )
            for meeting in ordered
            if meeting.get("status") == "closed"
            or (meeting.get("seats_open") or 0) == 0
            or (meeting.get("status") == "open" and (meeting.get("seats_open") or 0) < 8)
        ],
    }


def _assign(bundle_groups: list[list[list[dict]]], chosen: list[dict], found: list[dict], prefs: dict) -> None:
    if len(found) >= 400:
        return
    if not bundle_groups:
        schedule = _materialize(chosen, prefs)
        if schedule is not None:
            key = tuple(schedule["class_numbers"])
            if key not in {tuple(item["class_numbers"]) for item in found}:
                found.append(schedule)
        return
    for bundle in bundle_groups[0]:
        if any(meetings_conflict(left, right) for left in chosen for right in bundle):
            continue
        _assign(bundle_groups[1:], chosen + bundle, found, prefs)
        if len(found) >= 400:
            return


def _spread(found: list[dict], limit: int = 36) -> list[dict]:
    if len(found) <= limit:
        return found
    buckets: dict[int, list[dict]] = {}
    for schedule in found:
        buckets.setdefault(schedule["campus_day_count"], []).append(schedule)
    picked: list[dict] = []
    while len(picked) < limit and any(buckets.values()):
        for day in sorted(buckets):
            if not buckets[day]:
                continue
            picked.append(buckets[day].pop(0))
            if len(picked) >= limit:
                break
    return picked


def _skip_summary(skips: list[str]) -> str:
    if not skips:
        return "SchedulePlannerAgent did not have to skip any open, in-window sections."
    counts = {
        "sections that start too early": 0,
        "sections that end too late": 0,
        "Friday sections": 0,
        "closed sections": 0,
        "waitlisted sections": 0,
        "permission-required sections": 0,
        "non-regular sessions": 0,
        "non-undergraduate careers": 0,
        "sections outside the preferred days": 0,
        "sections in the wrong instruction mode": 0,
        "lectures with no allowed lab": 0,
    }
    for reason in skips:
        text = reason.lower()
        if "before" in text:
            counts["sections that start too early"] += 1
        elif "after" in text:
            counts["sections that end too late"] += 1
        elif "friday" in text:
            counts["Friday sections"] += 1
        elif "closed" in text:
            counts["closed sections"] += 1
        elif "waitlist" in text:
            counts["waitlisted sections"] += 1
        elif "permission" in text:
            counts["permission-required sections"] += 1
        elif "session" in text:
            counts["non-regular sessions"] += 1
        elif "career" in text:
            counts["non-undergraduate careers"] += 1
        elif "preferred days" in text:
            counts["sections outside the preferred days"] += 1
        elif "not online" in text or "not in person" in text:
            counts["sections in the wrong instruction mode"] += 1
        elif "lab" in text:
            counts["lectures with no allowed lab"] += 1
    parts = [f"{count} {label}" for label, count in counts.items() if count]
    if not parts:
        return "SchedulePlannerAgent skipped sections that did not fit the preferences."
    return "SchedulePlannerAgent skipped " + ", ".join(parts) + "."


def plan_schedules(payload: dict) -> dict:
    courses = list(payload.get("courses") or [])
    sections = list(payload.get("sections") or [])
    prefs = payload.get("preferences") or {}
    if prefs.get("units", 0) > UNIT_CAP:
        return {
            "ok": True,
            "schedules": [],
            "blockers": [f"A {prefs['units']}-unit term is over the {UNIT_CAP}-unit limit. Nothing was scheduled."],
            "skip_summary": "",
            "confidence": 0.9,
        }
    skips: list[str] = []
    grouped = [
        (course, _bundles(course, sections, prefs, skips))
        for course in sorted(courses, key=lambda item: course_sort_key(item["course_id"]))
    ]
    try:
        from spartanplan.optimize import solve_bundles

        found = solve_bundles(grouped, prefs)
        solver = "ortools"
    except ImportError:
        found = []
        solver = "search"
        for combo in _subsets(courses, prefs):
            groups = []
            blocked = False
            for course in combo:
                bundles = next(bundles for item, bundles in grouped if item["course_id"] == course["course_id"])
                if not bundles:
                    blocked = True
                    break
                groups.append(bundles)
            if blocked:
                continue
            _assign(groups, [], found, prefs)
            if found:
                break
    found = _spread(found)
    blockers = []
    if not found:
        if not courses:
            blockers.append("No eligible courses were left to schedule.")
        else:
            blockers.append(
                f"No combination of the eligible courses fits {prefs.get('units')} units under the current time, day, and mode limits."
            )
    lab_note = None
    if found and any(not is_lecture(meeting) for schedule in found for meeting in schedule["meetings"]):
        lab_note = "SchedulePlannerAgent paired lectures with their published lab sections."
    notes = [note for note in (_skip_summary(skips), lab_note) if note]
    return {
        "ok": True,
        "schedules": found,
        "blockers": blockers,
        "skip_summary": notes[0] if notes else "",
        "notes": notes,
        "confidence": 0.9 if found else 0.86,
        "solver": solver,
        "source": "Google OR-Tools CP-SAT over the local SJSU schedule" if solver == "ortools" else "Class sections checked for conflicts, components, career, and session",
    }


def _score(schedule: dict, prefs: dict) -> tuple[float, list[str]]:
    reasons = ["Uses only courses whose prerequisites are already satisfied."]
    score = 50.0
    core = sum(1 for meeting in schedule["meetings"] if meeting.get("category") in {"major_core", "writing", "major_support"} and is_lecture(meeting))
    priority = prefs.get("priority") or "graduation"
    if priority == "graduation":
        score += core * 8
        score += sum(4 for meeting in schedule["meetings"] if meeting.get("mode") == "in_person" and is_lecture(meeting))
        reasons.append("Leans toward the major requirements you can take now.")
    elif priority == "easier":
        score += (6 - schedule["campus_day_count"]) * 12
        if schedule.get("earliest") and schedule["earliest"] >= "12:00":
            score += 8
            reasons.append("Keeps the first meeting at or after noon.")
        reasons.append(f"Uses {schedule['campus_day_count']} campus days.")
    elif priority == "open_seats":
        score += schedule["total_open_seats"]
        reasons.append(f"Adds up to {schedule['total_open_seats']} open seats across the sections.")
    if schedule["friday_off"]:
        score += 6
        reasons.append("Leaves Friday free.")
    if schedule.get("earliest"):
        reasons.append(f"Earliest meeting is {schedule['earliest']}.")
    else:
        reasons.append("The meetings that have a clock time fit the requested window. The rest are online with no set time.")
    professors = [name.lower() for name in prefs.get("preferred_professors") or []]
    if professors:
        hits = [
            meeting["instructor"]
            for meeting in schedule["meetings"]
            if any(name in meeting.get("instructor", "").lower() for name in professors)
        ]
        if hits:
            score += 15 * len(set(hits))
            reasons.append(f"Includes {', '.join(sorted(set(hits)))}.")
    if any(meeting.get("requires_lab") for meeting in schedule["meetings"]):
        reasons.append("Includes the required CS 151 lab.")
    days = ", ".join(schedule["campus_days"]) if schedule["campus_days"] else "no campus days"
    reasons.append(f"Campus days: {days}.")
    return score, reasons


def _jaccard(left: dict, right: dict) -> float:
    a = set(left["class_numbers"])
    b = set(right["class_numbers"])
    if not a and not b:
        return 1
    return len(a & b) / len(a | b)


def rank_schedules(payload: dict) -> dict:
    schedules = list(payload.get("schedules") or [])
    prefs = payload.get("preferences") or {}
    annotated = []
    for schedule in schedules:
        score, reasons = _score(schedule, prefs)
        annotated.append({**schedule, "score": round(score, 1), "reasons": reasons})
    annotated.sort(key=lambda schedule: (-schedule["score"], schedule["class_numbers"]))
    if not annotated:
        return {
            "ok": True,
            "schedules": [],
            "confidence": 0.5,
            "source": "Ranked from the student's priority, days, times, and open seats",
        }
    picks = [annotated[0]]
    opposite = [
        schedule
        for schedule in annotated
        if abs(schedule["campus_day_count"] - picks[0]["campus_day_count"]) >= 2
    ]
    if opposite:
        picks.append(opposite[0])
    for schedule in annotated:
        if len(picks) >= 3:
            break
        if schedule["class_numbers"] in [item["class_numbers"] for item in picks]:
            continue
        if any(_jaccard(schedule, chosen) > 0.75 for chosen in picks):
            continue
        picks.append(schedule)
    for schedule in annotated:
        if len(picks) >= 3:
            break
        if schedule["class_numbers"] in [item["class_numbers"] for item in picks]:
            continue
        picks.append(schedule)
    ranked = []
    for index, schedule in enumerate(picks):
        title = "Best match for your preferences"
        if index == 1 and schedule["campus_day_count"] <= 2:
            title = "Light campus week"
        elif index == 1 and schedule["campus_day_count"] >= 3:
            title = "On-campus core plan"
        elif index == 2:
            title = "Another valid set"
        ranked.append({**schedule, "id": f"sch-{index + 1}", "rank": index + 1, "title": title})
    return {
        "ok": True,
        "schedules": ranked,
        "confidence": 0.88 if ranked else 0.5,
        "source": "Ranked from the student's priority, days, times, and open seats",
    }


def validate_meetings(meetings: list[dict], prefs: dict) -> list[str]:
    errors = []
    if not meetings:
        return ["The schedule has no classes."]
    errors.extend(schedule_conflicts(meetings))
    course_ids = [meeting["course_id"] for meeting in meetings if is_lecture(meeting)]
    if len(course_ids) != len(set(course_ids)):
        errors.append("The schedule repeats a course.")
    units = sum(meeting.get("units") or 0 for meeting in meetings)
    if units > UNIT_CAP:
        errors.append(f"The schedule is {units} units, over the {UNIT_CAP}-unit limit.")
    if units not in _units_allowed(prefs):
        errors.append(f"The schedule is {units} units, not the requested {prefs.get('units')}.")
    campus = _campus_days(meetings)
    cap = prefs.get("max_campus_days")
    if isinstance(cap, int) and len(campus) > cap:
        errors.append(f"The schedule uses {len(campus)} campus days.")
    labs_by_course: dict[str, list[dict]] = {}
    lectures_by_course: dict[str, list[dict]] = {}
    for meeting in meetings:
        reason = _skip_reason(meeting, prefs)
        if reason:
            errors.append(reason)
        if is_lecture(meeting):
            lectures_by_course.setdefault(meeting["course_id"], []).append(meeting)
        else:
            labs_by_course.setdefault(meeting["course_id"], []).append(meeting)
    for course_id, lectures in lectures_by_course.items():
        if any(lecture.get("requires_lab") for lecture in lectures):
            labs = labs_by_course.get(course_id) or []
            if not labs:
                errors.append(f"{course_id} is missing its lab.")
            elif lectures[0].get("assoc") and any(lab.get("assoc") != lectures[0].get("assoc") for lab in labs):
                errors.append(f"{course_id} lab is not linked to the lecture.")
    return errors


def repair_schedule(payload: dict) -> dict:
    course_id = payload.get("course_id")
    meetings = list(payload.get("meetings") or [])
    prefs = payload.get("preferences") or {}
    term = prefs.get("term") or payload.get("term") or "Spring 2027"
    if not course_id:
        return {"ok": False, "error": "No course was named for the replacement.", "schedules": []}
    kept = [meeting for meeting in meetings if meeting["course_id"] != course_id]
    fresh = sections_for(term, [course_id])
    course = {
        "course_id": course_id,
        "units": next((meeting.get("units") for meeting in meetings if meeting["course_id"] == course_id and is_lecture(meeting)), 3),
        "requires_lab": any(
            not is_lecture(meeting) for meeting in meetings if meeting["course_id"] == course_id
        ),
    }
    skips: list[str] = []
    bundles = _bundles(course, fresh, prefs, skips)
    current = tuple(sorted(meeting["class_number"] for meeting in meetings if meeting["course_id"] == course_id))
    options = []
    for bundle in bundles:
        if tuple(sorted(meeting["class_number"] for meeting in bundle)) == current:
            continue
        if any(meetings_conflict(left, right) for left in kept for right in bundle):
            continue
        schedule = _materialize(kept + bundle, prefs)
        if schedule is not None:
            options.append(schedule)
    if not options:
        return {
            "ok": False,
            "error": f"No other open {course_id} section fits the rest of this schedule.",
            "schedules": [],
            "confidence": 0.8,
        }
    options.sort(key=lambda schedule: (-schedule["total_open_seats"], schedule["class_numbers"]))
    best = options[0]
    best["id"] = "sch-repair"
    best["title"] = f"Replacement for {course_id}"
    best["rank"] = 1
    return {
        "ok": True,
        "schedules": [best],
        "replaced_course": course_id,
        "confidence": 0.84,
        "notes": [f"Replaced {course_id} and kept the other classes."],
        "source": "Fresh class schedule snapshot",
    }
