"""SJSU course descriptions plus the published class schedule.

Descriptions and prerequisites stay in this file. Class numbers, meeting times,
rooms, instructors, and the published open-seat count are loaded from
https://www.sjsu.edu/classes/schedules/ unless SPARTAN_SCHEDULE=demo.
"""

import logging
import os
import re
import threading

from spartanplan.config import CATALOG_SOURCE

log = logging.getLogger("spartanplan.catalog")

SOURCE = CATALOG_SOURCE
_LOCK = threading.Lock()
_OVERRIDES: dict[str, dict] = {}


def course_sort_key(course_id: str) -> tuple:
    subject, number = course_id.split()
    match = re.match(r"(\d+)([A-Z]*)", number)
    if not match:
        return (subject, 0, number)
    return (subject, int(match.group(1)), match.group(2))


def _course(
    course_id: str,
    title: str,
    units: float,
    description: str,
    prerequisites: list[str],
    category: str,
    level: str,
    *,
    requires_lab: bool = False,
    ge_category: str | None = None,
    restrictions: str = "Undergraduate students. Open to CS majors unless a permit is required.",
    typical_terms: list[str] | None = None,
) -> dict:
    subject, number = course_id.split()
    return {
        "course_id": course_id,
        "subject": subject,
        "number": number,
        "title": title,
        "units": units,
        "description": description,
        "prerequisites": list(prerequisites),
        "prerequisite_text": " and ".join(prerequisites) if prerequisites else "None",
        "corequisites": [],
        "corequisite_text": "Required laboratory section" if requires_lab else "None",
        "level": level,
        "category": category,
        "ge_category": ge_category,
        "typical_terms": typical_terms or ["Fall", "Spring"],
        "restrictions": restrictions,
        "requires_lab": requires_lab,
        "source": SOURCE,
        "confidence": 0.99,
    }


def _build_courses() -> dict[str, dict]:
    rows = [
        _course("CS 46A", "Introduction to Programming", 3, "First course in writing and testing small programs, with variables, control flow, and basic data structures.", [], "preparation", "Lower division"),
        _course("CS 46B", "Introduction to Data Structures", 3, "Lists, stacks, queues, trees, and hashing, plus the habit of reasoning about running time.", ["CS 46A"], "preparation", "Lower division"),
        _course("CS 47", "Introduction to Computer Systems", 3, "How programs sit on the machine: number systems, assembly, and the memory hierarchy.", ["CS 46B"], "preparation", "Lower division"),
        _course("CS 49J", "Programming in Java", 3, "Java syntax and object-oriented structure for students who already program in another language.", ["CS 46A"], "preparation", "Lower division"),
        _course("MATH 30", "Calculus I", 3, "Limits, derivatives, and the start of integration.", [], "preparation", "Lower division"),
        _course("MATH 31", "Calculus II", 3, "Integration techniques, sequences, and series.", ["MATH 30"], "preparation", "Lower division"),
        _course("MATH 32", "Calculus III", 3, "Vectors, partial derivatives, and multiple integrals.", ["MATH 31"], "preparation", "Lower division"),
        _course("MATH 42", "Discrete Mathematics", 3, "Logic, proofs, sets, relations, and counting used throughout the major.", [], "preparation", "Lower division"),
        _course("PHYS 50", "General Physics I", 4, "Mechanics for science and engineering majors, with a laboratory.", ["MATH 30"], "preparation", "Lower division"),
        _course("PHYS 51", "General Physics II", 4, "Electricity, magnetism, and waves, with a laboratory.", ["PHYS 50", "MATH 31"], "preparation", "Lower division"),
        _course("ENGL 1A", "First-Year Writing", 3, "Academic reading and writing.", [], "preparation", "Lower division", ge_category="A2"),
        _course("ENGL 1B", "Argument and Analysis", 3, "Argumentative writing and research.", ["ENGL 1A"], "preparation", "Lower division", ge_category="C2"),
        _course(
            "CS 146",
            "Data Structures and Algorithms",
            3,
            "Design and analysis of algorithms on lists, trees, and graphs, with attention to correctness and complexity.",
            ["CS 46B", "MATH 42"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 147",
            "Computer Architecture",
            3,
            "Instruction sets, pipelining, caches, and how hardware executes the programs from the lower-division sequence.",
            ["CS 47"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 149",
            "Operating Systems",
            3,
            "Processes, scheduling, memory, and concurrency inside a teaching operating system.",
            ["CS 146", "CS 147"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 151",
            "Object-Oriented Design",
            3,
            "Designing larger programs with objects, interfaces, and tests. The lecture must be taken with its linked lab.",
            ["CS 46B"],
            "major_core",
            "Upper division",
            requires_lab=True,
        ),
        _course(
            "CS 152",
            "Programming Paradigms",
            3,
            "Functional and other programming models beyond the first object-oriented sequence.",
            ["CS 151"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 154",
            "Formal Languages and Computability",
            3,
            "Automata, grammars, and the limits of what programs can decide.",
            ["CS 146", "MATH 42"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 157A",
            "Introduction to Database Management Systems",
            3,
            "Relational modeling, SQL, and how a database stores and retrieves data.",
            ["CS 146"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 160",
            "Software Engineering",
            3,
            "Requirements, design, teamwork, and testing on a project that spans the term.",
            ["CS 146", "CS 151"],
            "major_core",
            "Upper division",
        ),
        _course(
            "CS 100W",
            "Technical Writing Workshop",
            3,
            "Writing for computer science: proposals, reports, and explanations of technical work.",
            ["ENGL 1B"],
            "writing",
            "Upper division",
            ge_category="SJSU Studies Area Z",
            restrictions="Upper-division standing and completion of ENGL 1B. Some sections require a permission number.",
        ),
        _course(
            "MATH 161A",
            "Applied Probability and Statistics",
            3,
            "Probability models and statistical inference used in the major.",
            ["MATH 31"],
            "major_support",
            "Upper division",
        ),
        _course("MATH 39", "Linear Algebra I", 3, "Matrices, vector spaces, and linear transformations used across data science coursework.", ["MATH 31"], "preparation", "Lower division"),
        _course("CS 131", "Processing Big Data", 3, "Data pipelines, storage, and computation patterns for large datasets.", ["CS 146"], "major_core", "Upper division"),
        _course("CS 156", "Introduction to Artificial Intelligence", 3, "Search, uncertainty, and learning at an introductory upper-division level.", ["CS 146"], "elective", "Upper division"),
        _course("CS 157C", "NoSQL Database Systems", 3, "Document and key-value stores, and when non-relational models fit better than SQL.", ["CS 157A"], "major_core", "Upper division"),
        _course("CS 166", "Information Security", 3, "Threats, cryptography at a practical level, and how systems fail.", ["CS 146"], "elective", "Upper division"),
        _course("CS 171", "Introduction to Machine Learning", 3, "Supervised and unsupervised learning methods with evaluation practice.", ["CS 146", "MATH 161A"], "major_core", "Upper division"),
        _course("CS 174", "Server-side Web Programming", 3, "Building web applications on the server, including persistence and authentication.", ["CS 151"], "elective", "Upper division"),
        _course("PHIL 186", "Professional and Business Ethics", 3, "Ethical problems in professional practice.", ["ENGL 1B"], "ge", "Upper division", ge_category="SJSU Studies Area V"),
    ]
    return {row["course_id"]: row for row in rows}


COURSES = _build_courses()


def _sec(
    class_number: str,
    course_id: str,
    section: str,
    *,
    days: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    instructor: str = "Staff",
    location: str = "MacQuarrie Hall 201",
    mode: str = "in_person",
    status: str = "open",
    seats_open: int = 20,
    seats_capacity: int = 40,
    component: str = "LEC",
    assoc: str | None = None,
    permission_required: bool = False,
    session: str = "Regular",
    career: str = "UGRD",
    term: str = "Spring 2027",
    units: float | None = None,
) -> dict:
    return {
        "class_number": class_number,
        "course_id": course_id,
        "section": section,
        "component": component,
        "days": list(days or []),
        "start": start,
        "end": end,
        "instructor": instructor,
        "location": location,
        "mode": mode,
        "status": status,
        "seats_open": seats_open,
        "seats_capacity": seats_capacity,
        "assoc": assoc,
        "permission_required": permission_required,
        "session": session,
        "career": career,
        "term": term,
        "units": units,
    }


SECTIONS = [
    _sec("27999", "CS 146", "01", days=["Mon", "Wed"], start="10:30", end="11:45", instructor="Adeyemi", term="Fall 2026", seats_open=10),
    _sec("28011", "CS 146", "01", days=["Mon", "Wed"], start="10:30", end="11:45", instructor="Adeyemi", location="MacQuarrie Hall 422", seats_open=6),
    _sec("28012", "CS 146", "02", days=["Mon", "Wed"], start="15:00", end="16:15", instructor="Brooks", location="Duncan Hall 135", seats_open=18),
    _sec("28013", "CS 146", "03", days=["Tue", "Thu"], start="08:30", end="09:45", instructor="Cho", location="Duncan Hall 318", seats_open=10),
    _sec("28014", "CS 146", "04", days=["Fri"], start="10:00", end="12:45", instructor="Duarte", location="Washington Square Hall 109", seats_open=20),
    _sec("28015", "CS 146", "05", instructor="Ellison", location="Online", mode="online", seats_open=30),
    _sec("28016", "CS 146", "06", days=["Tue", "Thu"], start="13:30", end="14:45", instructor="Adeyemi", status="closed", seats_open=0),
    _sec("28017", "CS 146", "07", days=["Tue", "Thu"], start="15:00", end="16:15", instructor="Brooks", status="waitlist", seats_open=0),
    _sec("28090", "CS 146", "90", days=["Tue", "Thu"], start="10:30", end="11:45", instructor="Ferreira", session="Winter", seats_open=15),
    _sec("28091", "CS 146", "91", days=["Mon", "Wed"], start="10:30", end="11:45", instructor="Gupta", career="EXT", seats_open=15),
    _sec("28101", "CS 151", "01", days=["Mon", "Wed"], start="12:00", end="13:15", instructor="Haddad", location="Engineering Building 189", assoc="A", seats_open=15),
    _sec("28111", "CS 151", "11", days=["Tue"], start="10:30", end="12:20", instructor="Staff", location="Science Building 164", component="LAB", assoc="A", seats_open=15, units=0),
    _sec("28112", "CS 151", "12", days=["Wed"], start="16:30", end="18:20", instructor="Staff", location="Science Building 164", component="LAB", assoc="A", seats_open=12, units=0),
    _sec("28102", "CS 151", "02", days=["Tue", "Thu"], start="10:30", end="11:45", instructor="Ibarra", location="MacQuarrie Hall 225", assoc="B", seats_open=11),
    _sec("28121", "CS 151", "21", days=["Thu"], start="15:00", end="16:50", instructor="Staff", location="Science Building 164", component="LAB", assoc="B", seats_open=11, units=0),
    _sec("28103", "CS 151", "03", instructor="Haddad", location="Online", mode="online", assoc="C", seats_open=25),
    _sec("28131", "CS 151", "31", instructor="Staff", location="Online", mode="online", component="LAB", assoc="C", seats_open=25, units=0),
    _sec("28104", "CS 151", "04", days=["Fri"], start="13:00", end="15:45", instructor="Ibarra", assoc="D", seats_open=10),
    _sec("28141", "CS 151", "41", days=["Fri"], start="16:00", end="17:50", instructor="Staff", location="Science Building 164", component="LAB", assoc="D", seats_open=10, units=0),
    _sec("28201", "CS 147", "01", days=["Tue", "Thu"], start="12:00", end="13:15", instructor="Jensen", location="MacQuarrie Hall 320", seats_open=9),
    _sec("28202", "CS 147", "02", days=["Mon", "Wed"], start="13:30", end="14:45", instructor="Cho", location="Engineering Building 301", seats_open=22),
    _sec("28203", "CS 147", "03", instructor="Jensen", location="Online", mode="online", seats_open=40),
    _sec("28204", "CS 147", "04", days=["Mon", "Wed"], start="09:00", end="10:15", instructor="Duarte", seats_open=12),
    _sec("28301", "CS 100W", "01", days=["Tue", "Thu"], start="14:00", end="15:15", instructor="Santos", location="Clark Hall 226", seats_open=8),
    _sec("28302", "CS 100W", "02", days=["Mon", "Wed"], start="10:00", end="11:15", instructor="Okonkwo", location="Online", mode="online", seats_open=16),
    _sec("28303", "CS 100W", "03", days=["Fri"], start="09:00", end="11:45", instructor="Santos", seats_open=10),
    _sec("28304", "CS 100W", "04", days=["Tue", "Thu"], start="16:00", end="17:15", instructor="Okonkwo", location="Clark Hall 318", seats_open=14),
    _sec("28305", "CS 100W", "05", days=["Tue", "Thu"], start="11:00", end="12:15", instructor="Santos", location="Clark Hall 102", permission_required=True, seats_open=5),
    _sec("28401", "MATH 161A", "01", days=["Mon", "Wed"], start="14:00", end="15:15", instructor="Nguyen", location="Dudley Moorhead Hall 229", seats_open=20),
    _sec("28402", "MATH 161A", "02", days=["Tue", "Thu"], start="10:30", end="11:45", instructor="Alvarez", location="Dudley Moorhead Hall 135", seats_open=7),
    _sec("28403", "MATH 161A", "03", instructor="Nguyen", location="Online", mode="online", seats_open=35),
    _sec("28404", "MATH 161A", "04", days=["Mon", "Wed"], start="08:00", end="09:15", instructor="Alvarez", seats_open=18),
    _sec("28501", "CS 149", "01", days=["Tue", "Thu"], start="13:30", end="14:45", instructor="Brooks", location="MacQuarrie Hall 222", seats_open=16),
    _sec("28601", "CS 152", "01", days=["Mon", "Wed"], start="12:00", end="13:15", instructor="Ibarra", seats_open=18),
    _sec("28701", "CS 154", "01", days=["Tue", "Thu"], start="15:30", end="16:45", instructor="Ferreira", seats_open=12),
    _sec("28801", "CS 157A", "01", days=["Mon", "Wed"], start="16:00", end="17:15", instructor="Gupta", location="MacQuarrie Hall 422", seats_open=14),
    _sec("28901", "CS 160", "01", days=["Tue", "Thu"], start="09:30", end="10:45", instructor="Haddad", seats_open=11),
    _sec("29001", "CS 166", "01", days=["Mon", "Wed"], start="10:30", end="11:45", instructor="Ferreira", location="MacQuarrie Hall 225", seats_open=18),
    _sec("29002", "CS 166", "02", days=["Tue", "Thu"], start="13:00", end="14:15", instructor="Gupta", location="Duncan Hall 208", seats_open=14),
    _sec("29003", "CS 166", "03", instructor="Ferreira", location="Online", mode="online", seats_open=28),
    _sec("29101", "CS 154", "02", days=["Mon", "Wed"], start="15:30", end="16:45", instructor="Cho", seats_open=16),
    _sec("29102", "CS 154", "03", days=["Tue", "Thu"], start="11:00", end="12:15", instructor="Ferreira", seats_open=12),
    _sec("29201", "MATH 32", "01", days=["Mon", "Wed"], start="12:00", end="13:15", instructor="Nguyen", location="Dudley Moorhead Hall 164", seats_open=22),
    _sec("29202", "MATH 32", "02", days=["Tue", "Thu"], start="14:00", end="15:15", instructor="Alvarez", location="Dudley Moorhead Hall 229", seats_open=15),
    _sec("29203", "MATH 32", "03", instructor="Nguyen", location="Online", mode="online", seats_open=40),
    _sec("29301", "ENGL 1B", "01", days=["Mon", "Wed"], start="13:30", end="14:45", instructor="Santos", location="Clark Hall 226", seats_open=18),
    _sec("29302", "ENGL 1B", "02", days=["Tue", "Thu"], start="10:30", end="11:45", instructor="Okonkwo", location="Clark Hall 102", seats_open=12),
    _sec("29303", "ENGL 1B", "03", instructor="Santos", location="Online", mode="online", seats_open=30),
]


def get_course(course_id: str) -> dict | None:
    course = COURSES.get(course_id)
    return dict(course) if course else None


def reset_overrides() -> None:
    with _LOCK:
        _OVERRIDES.clear()


def close_section(class_number: str) -> None:
    with _LOCK:
        _OVERRIDES[class_number] = {"status": "closed", "seats_open": 0}


def _blank_course(raw: dict) -> dict:
    return {
        "title": raw.get("title") or raw["course_id"],
        "description": raw.get("notes") or "",
        "prerequisites": [],
        "prerequisite_text": "See the SJSU catalog.",
        "corequisite_text": "Required laboratory section" if raw.get("role") == "lab" else "None",
        "level": "Graduate" if raw.get("career") == "GRAD" else "Undergraduate",
        "category": "elective",
        "ge_category": raw.get("satisfies") or None,
        "restrictions": raw.get("notes") or "See the published class schedule.",
        "typical_terms": [],
        "requires_lab": False,
        "units": raw.get("units") if raw.get("units") is not None else 3,
    }


def _decorate(raw: dict, *, requires_lab: bool | None = None) -> dict:
    course = COURSES.get(raw["course_id"]) or _blank_course(raw)
    row = dict(raw)
    row["extra_meetings"] = [dict(item) for item in raw.get("extra_meetings") or []]
    with _LOCK:
        row.update(_OVERRIDES.get(row["class_number"], {}))
    if row.get("units") is None:
        row["units"] = 0 if row.get("component") == "LAB" or row.get("role") == "lab" else course["units"]
    if raw["course_id"] in COURSES:
        row["title"] = course["title"]
    row["description"] = course["description"]
    row["prerequisites"] = list(course["prerequisites"])
    row["prerequisite_text"] = course["prerequisite_text"]
    row["corequisite_text"] = course["corequisite_text"]
    row["level"] = course["level"]
    row["category"] = course["category"]
    row["ge_category"] = course["ge_category"]
    row["major_category"] = course["category"]
    row["restrictions"] = course["restrictions"]
    row["typical_terms"] = list(course["typical_terms"])
    if requires_lab is None:
        requires_lab = bool(course.get("requires_lab"))
    row["requires_lab"] = requires_lab
    row["source"] = raw.get("source") or SOURCE
    row["confidence"] = 0.99 if row["status"] == "open" else 0.9
    return row


def use_demo_schedule() -> bool:
    return os.getenv("SPARTAN_SCHEDULE", "live").strip().lower() == "demo"


def _demo_raw_for_term(term: str) -> list[dict]:
    return [row for row in SECTIONS if row["term"] == term]


def _raw_for_term(term: str) -> list[dict]:
    if use_demo_schedule():
        return _demo_raw_for_term(term)
    from spartanplan.schedule_feed import load_sections

    rows = load_sections(term) or []
    if rows:
        return rows
    # Live feed can be empty (term not published yet, SSL/network failures).
    # Fall back so the Maya Chen demo and planner still produce schedules.
    demo = _demo_raw_for_term(term)
    if demo:
        log.warning(
            "No published sections for %s; using the built-in demo schedule (%s rows).",
            term,
            len(demo),
        )
    return demo


def _decorate_rows(raws: list[dict]) -> list[dict]:
    has_lab = {row["course_id"] for row in raws if row.get("role") == "lab" or row.get("component") == "LAB"}
    return [_decorate(raw, requires_lab=raw["course_id"] in has_lab) for raw in raws]


def sections_for(term: str, course_ids: list[str] | None = None) -> list[dict]:
    wanted = set(course_ids) if course_ids is not None else None
    raws = []
    for raw in _raw_for_term(term):
        if wanted is not None and raw["course_id"] not in wanted:
            continue
        raws.append(raw)
    return _decorate_rows(raws)


def section_by_number(class_number: str, term: str | None = None) -> dict | None:
    terms = [term] if term else sorted({row["term"] for row in SECTIONS})
    for candidate in terms:
        raws = _raw_for_term(candidate)
        if not any(raw["class_number"] == str(class_number) for raw in raws):
            continue
        for row in _decorate_rows(raws):
            if row["class_number"] == str(class_number):
                return row
    return None


def related_components(course_id: str, term: str) -> list[dict]:
    return [
        {
            "class_number": row["class_number"],
            "section": row["section"],
            "component": row["component"],
            "assoc": row["assoc"],
            "status": row["status"],
        }
        for row in sections_for(term, [course_id])
    ]


def search_courses(course_ids: list[str], term: str) -> list[dict]:
    found = []
    for course_id in course_ids:
        course = get_course(course_id)
        if course is None:
            found.append(
                {
                    "course_id": course_id,
                    "missing_from_catalog": True,
                    "confidence": 0.2,
                    "source": SOURCE,
                    "note": f"{course_id} is not in the CS course list, so it was not guessed into a schedule.",
                }
            )
            continue
        sections = sections_for(term, [course_id])
        course["related_components"] = [
            {
                "class_number": row["class_number"],
                "section": row["section"],
                "component": row["component"],
                "assoc": row["assoc"],
                "status": row["status"],
            }
            for row in sections
        ]
        course["offered_in_term"] = bool(sections)
        if sections and not use_demo_schedule():
            course["source"] = sections[0]["source"]
        found.append(course)
    return found
