"""Turn internal timeline lines into the sentences ASI:One should say."""

import json
import re

_SKIPPED = re.compile(r"^Skipped (.+)\.$")
_SKIP_PART = re.compile(r"^(\d+)\s+(.+)$")
_FOUND = re.compile(r"^(\d+) schedules(?: with Google OR-Tools)?\.$")
_READING = re.compile(r"^Reading (\d+) files?\.$")
_DOCS = re.compile(r"^DocumentReaderAgent found (\d+) completed CS (courses?)\.$")
_AUDIT = re.compile(r"^(\d+) done, (\d+) open\.$")
_CATALOG = re.compile(r"^CatalogSearchAgent found (\d+) courses satisfying your remaining requirements\.$")
_SECTIONS = re.compile(r"^(\d+) sections for (.+)\.$")
_PLANNING = re.compile(r"^Planning (.+), (\d+) units\.$")
_QUEUED = re.compile(r"^CoordinatorAgent queued the Maya Chen demo for (.+)\.$")
_RANKED = re.compile(r"^ScheduleRankingAgent ranked \d+ schedules\.$")
_SELECTED = re.compile(r'^Selected "(.+)"\. Nothing added yet\.$')
_CLEARED = re.compile(r"^Cleared (.+)\.$")
_REJECTED = re.compile(
    r"^PrerequisiteCheckerAgent rejected (.+?) because (.+?) (?:was|were) not found\.(?:\s*Evidence:.*)?$",
    re.DOTALL,
)
_SEARCHING = re.compile(r"^Searching (.+)\.$")

_SKIP_REASON = {
    "early": "start earlier than you wanted",
    "late": "run later than you wanted",
    "Friday": "meet on Friday",
    "closed": "are already closed",
    "waitlist": "are waitlist only",
    "permission": "need permission to enroll",
    "other session": "belong to a different session",
    "non-undergrad": "aren't undergraduate sections",
    "off preferred days": "meet on days you didn't pick",
    "wrong mode": "aren't the kind of class you asked for",
    "lecture without a lab": "don't have a matching lab",
}

_WORKING = {
    "Auditing requirements.": "I'm checking which requirements you still have open.",
    "Searching the catalog.": "I'm looking those courses up in the catalog.",
    "Checking prerequisites.": "I'm checking which of those you can actually take.",
    "Building schedules.": "I'm building schedules that don't overlap.",
    "Ranking schedules.": "I'm putting the ones that fit in order.",
    "Rechecking class numbers.": "I'm checking those class numbers are still open.",
    "Adding approved classes.": "Chrome should open on this computer. Sign in, and I'll add these to the shopping cart.",
    "Watching sections.": "I'll keep an eye on the seats from here.",
    "Still working. Request saved.": "I'm still finishing the last step. I'll take that next.",
}


def _when(meeting: dict) -> str:
    days = meeting.get("days") or []
    if not days and meeting.get("mode") == "online":
        return "online, no set time"
    day_text = ", ".join(days) if days else "time not set"
    if meeting.get("start") and meeting.get("end"):
        return f"{day_text} {meeting['start']}–{meeting['end']}"
    return day_text


def _cell(value) -> str:
    return " ".join(str(value or "—").split()).replace("|", "/")


def _markdown_table(headers: list[str], rows: list[list]) -> str:
    head = "| " + " | ".join(_cell(cell) for cell in headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join([head, rule, *body])


def _seat_label(meeting: dict) -> str:
    seats = meeting.get("seats_open")
    if isinstance(seats, float) and seats.is_integer():
        seats = int(seats)
    if meeting.get("status") == "closed" or seats == 0:
        return "full"
    if isinstance(seats, int):
        word = "seat" if seats == 1 else "seats"
        return f"{seats} {word} open"
    if seats in (None, ""):
        return "—"
    return str(seats)


def _units_label(value) -> str:
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return value
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value if value is not None else "—")


def _meeting_row(meeting: dict) -> list:
    return [
        meeting.get("course_id") or "Class",
        meeting.get("component") or "—",
        meeting.get("section") or "—",
        meeting.get("class_number") or "—",
        _when(meeting),
        meeting.get("instructor") or "—",
        _seat_label(meeting),
    ]


_MEETING_HEADERS = ["Course", "Type", "Section", "Class", "When", "Instructor", "Seats"]


def _meetings_table(meetings: list) -> str:
    return _markdown_table(_MEETING_HEADERS, [_meeting_row(meeting) for meeting in meetings])


def format_criteria(prefs: dict | None) -> str:
    prefs = prefs or {}
    days = ", ".join(prefs.get("preferred_days") or []) or "Any day"
    friday = "Off" if prefs.get("friday_off") else "Allowed"
    cap = prefs.get("max_campus_days")
    cap_text = "No limit" if cap in (None, "") else f"At most {cap}"
    mode = {
        "any": "Online or in person",
        "online": "Online only",
        "in_person": "In person only",
    }.get(prefs.get("instruction_mode") or "any", "Online or in person")
    priority = {
        "graduation": "Graduation",
        "easier": "An easier week",
        "open_seats": "Open seats",
    }.get(prefs.get("priority") or "graduation", "Graduation")
    rows = [
        ["Semester", prefs.get("term") or "—"],
        ["Units", _units_label(prefs.get("units"))],
        ["Earliest class", prefs.get("earliest") or "—"],
        ["Latest class", prefs.get("latest") or "—"],
        ["Days", days],
        ["Friday", friday],
        ["Campus days", cap_text],
        ["Class type", mode],
        ["Priority", priority],
    ]
    professors = prefs.get("preferred_professors") or []
    if professors:
        rows.append(["Professors", ", ".join(professors)])
    return _markdown_table(["What you asked for", "Choice"], rows)


def potential_filled_question(schedules: list | None) -> str:
    """Ask about full sections, then answer from the schedules just offered."""
    seen: list[str] = []
    keys: set[tuple] = set()
    for schedule in schedules or []:
        for meeting in schedule.get("meetings") or []:
            seats = meeting.get("seats_open")
            if isinstance(seats, float) and seats.is_integer():
                seats = int(seats)
            full = meeting.get("status") in {"closed", "waitlist"} or (isinstance(seats, int) and seats == 0)
            if not full:
                continue
            course = meeting.get("course_id") or "A class"
            section = meeting.get("section")
            label = f"{course} section {section}" if section else course
            key = (course, section)
            if key in keys:
                continue
            keys.add(key)
            seen.append(label)
    question = "Have any potential classes filled?"
    if not seen:
        return f"{question} No. The sections in these schedules still have open seats."
    if len(seen) == 1:
        return f"{question} Yes. {seen[0]} is full."
    if len(seen) == 2:
        listed = f"{seen[0]} and {seen[1]}"
    else:
        listed = ", ".join(seen[:-1]) + f", and {seen[-1]}"
    return f"{question} Yes. {listed} are full."


def format_plan_reply(state: dict) -> str:
    """Greeting, the criteria, then the schedule tables."""
    prefs = state.get("preferences") or {}
    name = " ".join(str(state.get("student_name") or "").split())
    first = name.split()[0] if name else ""
    hello = f"Hi {first}," if first else "Hi,"
    term = prefs.get("term") or "this term"
    opening = (
        f"{hello} I put together {term} schedules from your documents. "
        "Here is what you asked for. The schedules are right below it. "
        "Nothing is added until you pick one and say approve, and I never click Finish Enrolling."
    )
    blocks = [opening, format_criteria(prefs)]
    relaxed = [item for item in (state.get("relaxations") or []) if item]
    if relaxed:
        blocks.append("I loosened a limit so a schedule would fit: " + "; ".join(relaxed) + ".")
    schedules = state.get("schedules") or []
    blocks.append(format_schedule_options(schedules, term if prefs.get("term") else None))
    blocks.append(potential_filled_question(schedules))
    return "\n\n".join(blocks)


def format_schedule_options(schedules: list | None, term: str | None = None) -> str:
    rows = list(schedules or [])
    if not rows:
        return "I don't have any schedules yet. Say plan demo and I'll build some."
    where = f" for {term}" if term else ""
    count = len(rows)
    if count == 1:
        intro = f"Here's the schedule that fits{where}."
    else:
        intro = f"Here are the {count} schedules that fit{where}."
    blocks = [intro]
    for schedule in rows:
        rank = schedule.get("rank") or "?"
        title = schedule.get("title") or "Another option"
        days = ", ".join(schedule.get("campus_days") or []) or "no campus days"
        units = _units_label(schedule.get("units"))
        summary = f"Rank {rank}. {title}\n{units} units, on campus {days}."
        if schedule.get("friday_off"):
            summary += " Friday is free."
        lines = [summary]
        explanation = schedule.get("explanation")
        if explanation:
            lines.append(explanation)
        lines.append(_meetings_table(schedule.get("meetings") or []))
        blocks.append("\n".join(lines))
    if count == 1:
        blocks.append("Say select 1, then approve, and I'll open the shopping cart.")
    else:
        choices = ", ".join(f"select {index}" for index in range(1, count + 1))
        blocks.append(f"Say {choices}. Then say approve and I'll open the shopping cart.")
    return "\n\n".join(blocks)


def _card_metadata(payload: dict) -> dict[str, str] | None:
    encoded = json.dumps(payload, separators=(",", ":"))
    if len(encoded) > 60_000:
        return None
    return {
        "card_protocol_version": "1",
        "requires_card_interaction": "true",
        "card_kind": "custom",
        "card_payload": encoded,
    }


def schedule_card_metadata(schedules: list | None) -> dict[str, str] | None:
    """Select buttons ASI:One draws under the schedule message."""
    children = []
    for schedule in schedules or []:
        try:
            rank = int(schedule.get("rank"))
        except (TypeError, ValueError):
            continue
        if rank < 1:
            continue
        children.append(
            {
                "type": "button",
                "label": f"Select {rank}",
                "primary": rank == 1,
                "action": {"selection": {"action": "select", "rank": rank}},
            }
        )
    if not children:
        return None
    return _card_metadata({"root": {"type": "group", "direction": "row", "gap": 8, "children": children}})


def approval_card_metadata() -> dict[str, str]:
    return _card_metadata(
        {
            "root": {
                "type": "group",
                "direction": "row",
                "gap": 8,
                "children": [
                    {
                        "type": "button",
                        "label": "Approve",
                        "primary": True,
                        "action": {"selection": {"action": "approve"}},
                    },
                    {
                        "type": "button",
                        "label": "Cancel",
                        "action": {"selection": {"action": "cancel"}},
                    },
                ],
            }
        }
    )


def format_confirmation(confirmation: dict | None) -> str:
    classes = (confirmation or {}).get("classes") or []
    if not classes:
        return "Say approve when you want these in the shopping cart."
    lines = ["Here's what I'll add if you say approve:", "", _meetings_table(classes), "", "Say approve to open the cart, or cancel to leave it."]
    return "\n".join(lines)


def _skip_sentence(body: str) -> str:
    clauses = []
    for part in body.split(","):
        match = _SKIP_PART.match(part.strip())
        if not match:
            return "I left out sections that didn't fit your limits."
        count = int(match.group(1))
        label = match.group(2)
        reason = _SKIP_REASON.get(label)
        noun = "section" if count == 1 else "sections"
        if reason:
            clauses.append(f"{count} {noun} that {reason}")
        else:
            clauses.append(f"{count} {noun} ({label})")
    if len(clauses) == 1:
        listed = clauses[0]
    else:
        listed = ", ".join(clauses[:-1]) + " and " + clauses[-1]
    return f"I left out {listed}."


def humanize_line(text: str) -> str | None:
    """Rewrite one timeline line. None means leave it out of the chat."""
    text = " ".join((text or "").split()) if "\n" not in (text or "") else (text or "").strip()
    if not text or text.startswith("You "):
        return None
    if text in _WORKING:
        return _WORKING[text]
    reading = _READING.match(text)
    if reading:
        count = int(reading.group(1))
        return "I'm reading your document." if count == 1 else f"I'm reading your {count} documents."
    searching = _SEARCHING.match(text)
    if searching and not text.startswith("Searching the catalog"):
        return f"I'm pulling the {searching.group(1)} class list."
    queued = _QUEUED.match(text)
    if queued:
        return f"I'll plan {queued.group(1)} for Maya Chen, using the sample documents."
    planning = _PLANNING.match(text)
    if planning:
        return f"I'm planning a {planning.group(2)}-unit {planning.group(1)}."
    if text == "MySJSU opens after you approve. You log in. Finish Enrolling is never clicked.":
        return "When you approve a schedule, Chrome opens here for MySJSU. You sign in yourself. I never click Finish Enrolling."
    docs = _DOCS.match(text)
    if docs:
        return f"Your documents show {docs.group(1)} completed CS {docs.group(2)}."
    if text.startswith("AP credit:"):
        names = text.split(":", 1)[1].strip().rstrip(".")
        return f"I also counted AP credit for {names}."
    if text.startswith("In progress, not counted:"):
        names = text.split(":", 1)[1].strip().rstrip(".")
        verb = "are" if "," in names else "is"
        return f"{names} {verb} in progress, so I'm not counting that as finished."
    audit = _AUDIT.match(text)
    if audit:
        return f"You've finished {audit.group(1)} requirements, and {audit.group(2)} are still open."
    catalog = _CATALOG.match(text)
    if catalog:
        count = int(catalog.group(1))
        noun = "course" if count == 1 else "courses"
        return f"I found {count} {noun} that cover what's left."
    sections = _SECTIONS.match(text)
    if sections:
        return f"{sections.group(2)} has {sections.group(1)} sections for those courses."
    cleared = _CLEARED.match(text)
    if cleared:
        return f"You can take {cleared.group(1)}."
    rejected = _REJECTED.match(text)
    if rejected:
        return f"{rejected.group(1)} has to wait. It needs {rejected.group(2)} first."
    if text == "No changes.":
        return "No. None of your classes filled up. They're still the same."
    if text == "No sections skipped.":
        return None
    if text == "Skipped sections that didn't fit.":
        return "I left out sections that didn't fit your limits."
    skipped = _SKIPPED.match(text)
    if skipped:
        return _skip_sentence(skipped.group(1))
    found = _FOUND.match(text)
    if found:
        count = int(found.group(1))
        noun = "schedule" if count == 1 else "schedules"
        return f"I found {count} {noun} with no time conflicts."
    if text == "Labs paired with lectures.":
        return "Labs are paired with their lectures."
    if _RANKED.match(text) or text == "Pick a schedule. You'll confirm before anything hits the cart.":
        return None
    selected = _SELECTED.match(text)
    if selected:
        return f"I'll go with {selected.group(1)}. Nothing goes in the cart until you say approve."
    if text.startswith("Approve these."):
        return None
    if text == "Unknown schedule.":
        return "I don't have that option. Say select 1, select 2, or select 3."
    if text == "Select a schedule first.":
        return "Choose one of the schedules first. Say select 1 for the top one."
    if text == "Not approved. Cart unchanged.":
        return "Okay. I left the cart as it is."
    if text == "Nothing to approve.":
        return "There's nothing waiting for approval yet. Pick a schedule with select 1 first."
    if text == "Approved. Rechecking classes first.":
        return "Got it. I'll make sure those sections are still open, then open the shopping cart."
    if text == "Finish Enrolling was not clicked.":
        return "I stopped at the shopping cart. Finish Enrolling was not clicked."
    if text.startswith("Relaxed: "):
        return "I loosened a preference so something would fit. " + text[len("Relaxed: "):]
    if text.startswith("No schedule fit."):
        return text.replace("No schedule fit.", "Nothing fit those limits.", 1)
    return text


def render_chat(state: dict, items: list[dict]) -> str:
    """Chat text for one burst of timeline lines."""
    spoken: list[str] = []
    show_options = False
    explanations = {
        (schedule.get("explanation") or "").strip()
        for schedule in (state.get("schedules") or [])
        if schedule.get("explanation")
    }
    for item in items:
        if item.get("agent") == "You":
            continue
        raw = item.get("text") or ""
        if raw.strip() in explanations:
            continue
        if raw.strip().startswith("Approve these."):
            spoken.append(format_confirmation(state.get("confirmation")))
            continue
        if _RANKED.match(" ".join(raw.split())) or raw.strip() == "Pick a schedule. You'll confirm before anything hits the cart.":
            show_options = True
        line = humanize_line(raw)
        if line:
            spoken.append(line)
    if show_options and state.get("schedules"):
        return format_plan_reply(state)
    return "\n\n".join(spoken)
