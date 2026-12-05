"""Published SJSU class schedule.

The enrollment cart accepts class numbers from this public table. It is not a
live seat feed from one.SJSU; open seats are whatever the schedule page last
published.
"""

import json
import logging
import re
import threading
import urllib.error
import urllib.request

from bs4 import BeautifulSoup

from spartanplan.config import DATA_DIR

log = logging.getLogger("spartanplan.schedule")

SEASONS = {"spring", "summer", "fall", "winter"}
USER_AGENT = "SpartanPlan/1.0 (SJSU class schedule)"

DAY_LETTERS = {
    "M": "Mon",
    "T": "Tue",
    "W": "Wed",
    "R": "Thu",
    "F": "Fri",
    "S": "Sat",
    "U": "Sun",
}
PRIMARY_TYPES = {"LEC", "DIS", "SEM", "SUP", "CLN", "WKS", "FLD", "IND", "PRA", "STU"}
TIME_RE = re.compile(r"(\d{1,2}):(\d{2})\s*(AM|PM)\s*-\s*(\d{1,2}):(\d{2})\s*(AM|PM)", re.I)
SECTION_RE = re.compile(r"^(.+?)\s+\(Section\s+([^)]+)\)$", re.I)
NUMBER_RE = re.compile(r"(\d+)")

_LOCK = threading.Lock()
_MEMORY: dict[str, list[dict]] = {}


def term_slug(term: str) -> str | None:
    parts = (term or "").strip().lower().split()
    if len(parts) != 2 or parts[0] not in SEASONS or not parts[1].isdigit():
        return None
    return f"{parts[0]}-{parts[1]}"


def schedule_urls(term: str) -> list[str]:
    slug = term_slug(term)
    if not slug:
        return []
    base = "https://www.sjsu.edu/classes/schedules"
    return [f"{base}/{slug}.php", f"{base}/archive/{slug}.php"]


def _cache_path(term: str):
    slug = term_slug(term)
    if not slug:
        return None
    return DATA_DIR / "schedules" / f"{slug}.json"


def _to_24(hour: str, minute: str, meridiem: str) -> str:
    value = int(hour)
    meridiem = meridiem.upper()
    if meridiem == "PM" and value != 12:
        value += 12
    if meridiem == "AM" and value == 12:
        value = 0
    return f"{value:02d}:{minute}"


def _day_token(token: str) -> list[str] | None:
    text = token.strip().upper()
    if not text or text == "TBA":
        return [] if text == "TBA" else None
    if any(char not in DAY_LETTERS for char in text):
        return None
    return [DAY_LETTERS[char] for char in text]


def meeting_patterns(days_text: str, times_text: str) -> list[dict]:
    """Turn the schedule's day and time cells into one or more meetings."""
    tokens = [part.strip() for part in re.split(r"[\n\r]+", times_text or "") if part.strip()]
    pending: list[str] | None = None
    patterns: list[dict] = []
    for token in tokens:
        days = _day_token(token)
        if days is not None and not TIME_RE.search(token):
            pending = days
            continue
        match = TIME_RE.search(token)
        if not match:
            continue
        start = _to_24(match.group(1), match.group(2), match.group(3))
        end = _to_24(match.group(4), match.group(5), match.group(6))
        if pending:
            day_list = pending
            pending = None
        else:
            day_list = _day_token(days_text or "") or []
        patterns.append({"days": day_list, "start": start, "end": end})

    if not patterns:
        return [{"days": [], "start": None, "end": None}]

    merged: list[dict] = []
    for pattern in patterns:
        if merged and merged[-1]["start"] == pattern["start"] and merged[-1]["end"] == pattern["end"]:
            for day in pattern["days"]:
                if day not in merged[-1]["days"]:
                    merged[-1]["days"].append(day)
            continue
        merged.append({"days": list(pattern["days"]), "start": pattern["start"], "end": pattern["end"]})
    return merged


def _clean_instructor(text: str) -> str:
    names = []
    for part in (text or "").split("/"):
        name = " ".join(part.split())
        if name and name not in names:
            names.append(name)
    return " / ".join(names) or "Staff"


def _clean_location(text: str) -> str:
    parts = []
    for part in re.split(r"[\n/]+", text or ""):
        place = " ".join(part.split())
        if place and place not in parts:
            parts.append(place)
    campus = [place for place in parts if place.upper() not in {"ONLINE", "HYBRID", "TBA"}]
    if campus:
        return campus[0]
    return parts[0] if parts else "TBA"


def _course_number(course_id: str) -> int:
    number = course_id.split()[-1] if course_id else ""
    match = NUMBER_RE.search(number)
    return int(match.group(1)) if match else 0


def _mode(label: str) -> str:
    text = (label or "").lower()
    if "online" in text and "hybrid" not in text:
        return "online"
    return "in_person"


def _cell_text(cell) -> str:
    for br in cell.find_all("br"):
        br.replace_with("\n")
    return cell.get_text()


def _section_row(cells: list[str], term: str, source: str) -> dict | None:
    if len(cells) < 13:
        return None
    match = SECTION_RE.match(" ".join(cells[0].split()))
    if not match:
        return None
    course_id = " ".join(match.group(1).split())
    section = match.group(2).strip()
    class_number = "".join(cells[1].split())
    if not class_number.isdigit():
        return None
    units_text = cells[5].strip()
    try:
        units = float(units_text) if units_text else None
    except ValueError:
        units = None
    component = cells[6].strip().upper() or "LEC"
    patterns = meeting_patterns(cells[7], cells[8])
    first, extra = patterns[0], patterns[1:]
    notes = " ".join(cells[13].split()) if len(cells) > 13 else ""
    seats_text = cells[12].strip()
    try:
        seats_open = int(seats_text)
    except ValueError:
        seats_open = 0
    role = "lab" if component == "LAB" else "lecture"
    if component == "LAB":
        units = 0
    number = _course_number(course_id)
    return {
        "class_number": class_number,
        "course_id": course_id,
        "section": section,
        "component": component,
        "role": role,
        "title": " ".join(cells[3].split()),
        "days": first["days"],
        "start": first["start"],
        "end": first["end"],
        "extra_meetings": extra,
        "instructor": _clean_instructor(cells[9]),
        "location": _clean_location(cells[10]),
        "mode": _mode(cells[2]),
        "status": "open" if seats_open > 0 else "closed",
        "seats_open": seats_open,
        "seats_capacity": None,
        "assoc": None,
        "permission_required": "permission" in notes.lower(),
        "session": "Regular",
        "career": "UGRD" if number < 200 else "GRAD",
        "term": term,
        "units": units,
        "notes": notes,
        "satisfies": " ".join(cells[4].split()),
        "source": source,
    }


def _mark_activity_labs(rows: list[dict]) -> list[dict]:
    primary = {row["course_id"] for row in rows if row["component"] in PRIMARY_TYPES}
    for row in rows:
        if row["component"] == "ACT" and row["course_id"] in primary:
            row["role"] = "lab"
            row["units"] = 0
        elif row["component"] == "LAB":
            row["role"] = "lab"
            row["units"] = 0
    return rows


def parse_schedule_html(html: str, term: str, source: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", id="classSchedule")
    if table is None:
        return []
    rows = []
    for tr in table.find_all("tr"):
        cells = [_cell_text(cell) for cell in tr.find_all(["th", "td"])]
        if not cells or cells[0].strip().lower() == "section":
            continue
        row = _section_row(cells, term, source)
        if row:
            rows.append(row)
    return _mark_activity_labs(rows)


def _read_json_cache(term: str) -> list[dict] | None:
    path = _cache_path(term)
    if path is None or not path.exists():
        return None
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    rows = payload.get("sections")
    return rows if isinstance(rows, list) and rows else None


def _ssl_context():
    try:
        import certifi
        import ssl

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def _download(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    context = _ssl_context()
    kwargs = {"timeout": 45}
    if context is not None:
        kwargs["context"] = context
    with urllib.request.urlopen(request, **kwargs) as response:
        raw = response.read()
    return raw.decode("utf-8", errors="replace")


def load_sections(term: str) -> list[dict] | None:
    """Return sections for a term from SQLite. The website is fetched only when that term is missing."""
    slug = term_slug(term)
    if slug is None:
        return None
    with _LOCK:
        cached = _MEMORY.get(slug)
    if cached is not None:
        return cached

    from spartanplan.schedule_db import read_term, replace_term

    stored = read_term(term)
    if stored:
        with _LOCK:
            _MEMORY[slug] = stored
        return stored

    seeded = _read_json_cache(term)
    if seeded:
        replace_term(term, seeded, source=seeded[0].get("source") or "")
        stored = read_term(term)
        with _LOCK:
            _MEMORY[slug] = stored
        log.info("Imported %s cached sections for %s into SQLite.", len(stored), term)
        return stored

    last_error = None
    for url in schedule_urls(term):
        try:
            html = _download(url)
            rows = parse_schedule_html(html, term, url)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            log.warning("Could not download %s: %s", url, exc)
            continue
        if not rows:
            log.warning("Schedule page had no class table: %s", url)
            continue
        replace_term(term, rows, source=url)
        with _LOCK:
            _MEMORY[slug] = rows
        log.info("Stored %s sections for %s in SQLite from %s", len(rows), term, url)
        return rows

    if last_error:
        log.error("No SJSU schedule for %s: %s", term, last_error)
    return None


def fetch_and_store(term: str) -> list[dict]:
    """Download one term and replace its SQLite rows. This is the ingest step, not a per-request fetch."""
    slug = term_slug(term)
    if slug is None:
        return []
    from spartanplan.schedule_db import replace_term

    for url in schedule_urls(term):
        try:
            html = _download(url)
            rows = parse_schedule_html(html, term, url)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.warning("Could not download %s: %s", url, exc)
            continue
        if not rows:
            log.warning("Schedule page had no class table: %s", url)
            continue
        replace_term(term, rows, source=url)
        with _LOCK:
            _MEMORY[slug] = rows
        log.info("Stored %s sections for %s in SQLite from %s", len(rows), term, url)
        return rows
    return []


def clear_cache() -> None:
    with _LOCK:
        _MEMORY.clear()
