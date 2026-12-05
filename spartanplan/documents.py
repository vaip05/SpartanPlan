"""Parse SpartanPlan sample documents and student uploads.

Supports the pipe-delimited demo exports and unofficial MySJSU-style
transcript PDFs/text. Images and empty PDFs are returned as unreadable
instead of being guessed.
"""

import base64
import re
from io import BytesIO
from pathlib import Path

from spartanplan.catalog import course_sort_key
from spartanplan.config import SAMPLES

COURSE_LINE = re.compile(
    r"^(Fall|Spring|Summer|Winter)\s+(\d{4})\s*\|\s*([A-Z]{2,5})\s*(\d+[A-Z]?)\s*\|\s*(.+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*([A-Z][A-Z0-9+\-]*)\s*\|\s*([A-Za-z]+)\s*$",
    re.IGNORECASE,
)
AP_LINE = re.compile(
    r"^AP\s+(.+?)\s*\|\s*score\s+(\d)\s*\|\s*([A-Z]{2,5})\s*(\d+[A-Z]?)\s*\|\s*(.+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*AP\s*$",
    re.IGNORECASE,
)
REQUIREMENT_LINE = re.compile(
    r"^([A-Z]{2,5})\s*(\d+[A-Z]?)\s*\|\s*(.+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*([A-Za-z_]+)\s*$"
)
NOTE_LINE = re.compile(r"^(.+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*(.+)$")
ROADMAP_LINE = re.compile(
    r"^(Fall|Spring|Summer|Winter)\s+(\d{4})\s*\|\s*([A-Z]{2,5})\s*(\d+[A-Z]?)(?:\s*\|\s*(.+))?$",
    re.IGNORECASE,
)
SEMESTER_HEADER = re.compile(
    r"^(Fall|Spring|Summer|Winter)\s+SEMESTER\s+(\d{4})\s*$",
    re.IGNORECASE,
)
UNOFFICIAL_GRADED = re.compile(
    r"^([A-Z]{2,5})\s+(\d+[A-Z]?)\s+(.+?)\s+(\d+\.\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)\s+([A-DF][+\-]?|CR|NC|W|WU|I|RP)\s+([\d.]+)\s*$",
    re.IGNORECASE,
)
UNOFFICIAL_OPEN = re.compile(
    r"^([A-Z]{2,5})\s+(\d+[A-Z]?)\s+(.+?)\s+(\d+\.\d+)\s*$",
    re.IGNORECASE,
)
UNOFFICIAL_AP = re.compile(
    r"^AP\s+(.+?)\s+(\d+\.\d+)\s+(Fall|Spring|Summer|Winter)\s+(\d{4})\s+(\d)\s*$",
    re.IGNORECASE,
)
SKIP_LINE = re.compile(
    r"^(UA\s+UG\s+UE|SEMESTER TOTAL|SJSU CUM|ALL COLLEGE|EXTERNAL CREDIT|UGD\s*-|DEGREE OBJECTIVE|"
    r"Undergraduate requirements|UNIVERSITY MEMORANDUM|UNDERGRADUATE RECORD|DEMO\s*/|SpartanPlan testing|"
    r"San Jose State University|STUDENT NUMBER|BIRTH MO/DAY|DATE PRINTED|-+\s*\d+\s+of\s+\d+|--+)",
    re.IGNORECASE,
)
META = {
    "student": re.compile(r"^(?:Student|STUDENT NAME):\s*(.+)$", re.IGNORECASE),
    "major": re.compile(r"^Major:\s*(.+)$", re.IGNORECASE),
    "catalog_year": re.compile(r"^Catalog year:\s*(.+)$", re.IGNORECASE),
}


def normalize_course_id(subject: str, number: str) -> str:
    return f"{subject.upper()} {number.upper()}"


def load_sample_documents() -> list[dict]:
    documents = []
    for path in sorted(Path(SAMPLES).glob("*.txt")):
        documents.append(
            {
                "name": path.name,
                "mime": "text/plain",
                "text": path.read_text(encoding="utf-8"),
            }
        )
    return documents


def _meta(line: str, into: dict) -> bool:
    for key, pattern in META.items():
        match = pattern.match(line)
        if match:
            into[key] = match.group(1).strip()
            return True
    return False


def _course_row(term: str, year: str, subject: str, number: str, title: str, units: str, grade: str, kind: str, source: str) -> dict:
    return {
        "course_id": normalize_course_id(subject, number),
        "title": title.strip(),
        "units": float(units),
        "grade": grade.upper(),
        "term": f"{term.title()} {year}",
        "kind": kind.lower(),
        "source": source,
    }


def _classify(text: str) -> str:
    head = text[:1200].lower()
    if "degree audit" in head:
        return "degree_audit"
    if "transfer credit" in head or "exam report" in head:
        return "transfer"
    if "academic roadmap" in head or "roadmap" in head:
        return "roadmap"
    if (
        "transcript" in head
        or "undergraduate record" in head
        or "student name:" in head
        or "semester total" in head
    ):
        return "transcript"
    return "unknown"


def _document_text(document: dict) -> str:
    text = document.get("text") or ""
    mime = (document.get("mime") or "").lower()
    name = (document.get("name") or "").lower()
    is_pdf = mime == "application/pdf" or name.endswith(".pdf")
    if not is_pdf:
        return text

    data = None
    b64 = document.get("b64")
    if b64:
        try:
            data = base64.b64decode(b64)
        except Exception:
            data = None
    elif text.lstrip().startswith("%PDF"):
        data = text.encode("latin-1", errors="ignore")
    if data is None:
        return text

    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(data))
        extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
        return extracted if extracted.strip() else text
    except Exception:
        return text


def _format_student_name(raw: str) -> str:
    name = raw.strip()
    if "," in name:
        last, first = [part.strip() for part in name.split(",", 1)]
        if first and last:
            return f"{first} {last}"
    return name


def _empty_partial(name: str, kind: str) -> dict:
    return {
        "name": name,
        "kind": kind,
        "student_name": None,
        "major": None,
        "catalog_year": None,
        "completed": [],
        "in_progress": [],
        "transfer": [],
        "ap_credits": [],
        "ge_satisfied": [],
        "ge_in_progress": [],
        "ge_remaining": [],
        "remaining_stated": [],
        "ambiguous_stated": [],
        "unclear": [],
        "roadmap": [],
        "unreadable": None,
        "confidence": 0.0,
    }


def _area_list(line: str) -> list[str]:
    areas = []
    for token in re.split(r"[,/\s]+", line.strip()):
        token = token.strip().upper()
        if re.fullmatch(r"[A-Z]\d?|[A-Z]", token) and token not in {"A", "I"}:
            areas.append(token)
        elif re.fullmatch(r"[A-Z]\d", token) or token in {"E", "F", "S", "V", "Z", "R", "C1", "C2", "D1", "D2", "A1", "A2", "A3", "B1", "B2", "B3", "B4"}:
            areas.append(token)
    # The regex above double-filters. Simpler second pass:
    found = []
    for token in re.split(r"[,]+", line):
        token = token.strip().upper()
        if re.fullmatch(r"[A-FSRVZ][0-9]?", token):
            found.append(token)
    return found


def parse_document(document: dict) -> dict:
    name = document.get("name") or "upload"
    mime = (document.get("mime") or "text/plain").lower()
    if mime.startswith("image/"):
        partial = _empty_partial(name, "image")
        partial["unreadable"] = {
            "name": name,
            "reason": "This file is an image. Export the audit or transcript as text so the courses can be checked instead of guessed.",
        }
        partial["confidence"] = 0.2
        return partial

    text = _document_text(document)
    if (mime == "application/pdf" or name.lower().endswith(".pdf")) and not text.strip():
        partial = _empty_partial(name, "pdf")
        partial["unreadable"] = {
            "name": name,
            "reason": "This PDF has no text layer. Export it as text or upload one of the sample documents.",
        }
        partial["confidence"] = 0.2
        return partial

    kind = _classify(text)
    partial = _empty_partial(name, kind)
    if kind == "unknown":
        partial["unreadable"] = {
            "name": name,
            "reason": "I couldn't tell what this file is. Upload a transcript, degree audit, transfer report, or academic roadmap.",
        }
        partial["confidence"] = 0.15
        return partial

    section = ""
    current_term = ""
    extracted = 0
    for raw_line in text.replace("\r\n", "\n").split("\n"):
        line = " ".join(raw_line.split()).strip()
        if not line:
            continue
        if _meta(line, partial):
            if partial.get("student"):
                partial["student_name"] = _format_student_name(partial.pop("student"))
            continue
        header = line.upper()
        semester = SEMESTER_HEADER.match(line)
        if semester:
            current_term = f"{semester.group(1).title()} {semester.group(2)}"
            section = "COMPLETED"
            continue
        if header in {
            "COMPLETED",
            "IN PROGRESS",
            "ENROLLED",
            "GE SATISFIED",
            "GE IN PROGRESS",
            "GE REMAINING",
            "REMAINING REQUIREMENTS",
            "AMBIGUOUS",
            "UNCLEAR",
            "EXAM CREDIT",
            "TRANSFER CREDIT",
            "RECOMMENDED",
            "STRETCH",
        }:
            section = "IN PROGRESS" if header == "ENROLLED" else header
            continue
        if SKIP_LINE.match(line):
            continue

        if kind == "transcript":
            match = COURSE_LINE.match(line)
            if match:
                row = _course_row(*match.groups(), name)
                extracted += 1
                if section == "IN PROGRESS" or row["grade"] == "IP":
                    partial["in_progress"].append(row)
                else:
                    partial["completed"].append(row)
                continue

            ap = UNOFFICIAL_AP.match(line)
            if ap:
                exam, units, term, year, score = ap.groups()
                partial["unclear"].append(
                    {
                        "detail": f"AP {exam.strip()} (score {score}, {term.title()} {year}, {units} UE) recorded without an articulated course id.",
                        "units": float(units),
                        "source": name,
                    }
                )
                extracted += 1
                continue

            graded = UNOFFICIAL_GRADED.match(line)
            if graded:
                subject, number, title, units, _ug, _ue, grade, _gp = graded.groups()
                row = _course_row(
                    *(current_term.split() or ["Unknown", "0000"]),
                    subject,
                    number,
                    title,
                    units,
                    grade,
                    "sjsu",
                    name,
                )
                if current_term:
                    row["term"] = current_term
                extracted += 1
                if section == "IN PROGRESS" or grade.upper() == "IP":
                    partial["in_progress"].append(row)
                else:
                    partial["completed"].append(row)
                continue

            open_row = UNOFFICIAL_OPEN.match(line)
            if open_row and section == "IN PROGRESS":
                subject, number, title, units = open_row.groups()
                term_parts = current_term.split() if current_term else ["Unknown", "0000"]
                row = _course_row(*term_parts, subject, number, title, units, "IP", "sjsu", name)
                if current_term:
                    row["term"] = current_term
                partial["in_progress"].append(row)
                extracted += 1
            continue
        elif kind == "transfer":
            ap = AP_LINE.match(line)
            if ap:
                _exam, score, subject, number, title, units = ap.groups()
                row = _course_row("AP", "0000", subject, number, title, units, "AP", "ap", name)
                row["term"] = f"AP score {score}"
                row["exam"] = _exam.strip()
                partial["ap_credits"].append(row)
                partial["transfer"].append(row)
                extracted += 1
                continue
            if section == "UNCLEAR":
                note = NOTE_LINE.match(line)
                detail = note.group(3).strip() if note else line
                partial["unclear"].append({"detail": detail, "units": float(note.group(2)) if note else None, "source": name})
                extracted += 1
        elif kind == "degree_audit":
            if section in {"GE SATISFIED", "GE IN PROGRESS", "GE REMAINING"}:
                areas = _area_list(line)
                key = {"GE SATISFIED": "ge_satisfied", "GE IN PROGRESS": "ge_in_progress", "GE REMAINING": "ge_remaining"}[section]
                partial[key].extend(areas)
                extracted += len(areas)
                continue
            if section == "REMAINING REQUIREMENTS":
                match = REQUIREMENT_LINE.match(line)
                if match:
                    subject, number, title, units, category = match.groups()
                    partial["remaining_stated"].append(
                        {
                            "course_id": normalize_course_id(subject, number),
                            "title": title.strip(),
                            "units": float(units),
                            "category": category,
                            "source": name,
                        }
                    )
                    extracted += 1
                continue
            if section == "AMBIGUOUS":
                note = NOTE_LINE.match(line)
                if note:
                    partial["ambiguous_stated"].append(
                        {
                            "name": note.group(1).strip(),
                            "units": float(note.group(2)),
                            "detail": note.group(3).strip(),
                            "source": name,
                        }
                    )
                    extracted += 1
            elif section == "UNCLEAR":
                partial["unclear"].append({"detail": line, "source": name})
                extracted += 1
        elif kind == "roadmap":
            match = ROADMAP_LINE.match(line)
            if match and section in {"RECOMMENDED", "STRETCH"}:
                term, year, subject, number, note = match.groups()
                partial["roadmap"].append(
                    {
                        "course_id": normalize_course_id(subject, number),
                        "term": f"{term.title()} {year}",
                        "kind": section.lower(),
                        "note": (note or "").strip(),
                        "source": name,
                    }
                )
                extracted += 1

    if extracted == 0 and not partial["student_name"]:
        partial["unreadable"] = {
            "name": name,
            "reason": f"{name} has a {kind.replace('_', ' ')} header but no course rows I can trust.",
        }
        partial["confidence"] = 0.3
    else:
        partial["confidence"] = 0.94 if extracted >= 3 or partial["remaining_stated"] or partial["ap_credits"] else 0.7
    return partial


def _dedupe(rows: list[dict]) -> list[dict]:
    found = {}
    for row in rows:
        found.setdefault(row["course_id"], row)
    return [found[key] for key in sorted(found, key=course_sort_key)]


def read_documents(payload: dict) -> dict:
    documents = payload.get("documents") or []
    if not documents:
        return {
            "ok": False,
            "error": "No documents were attached.",
            "confidence": 0,
            "completed": [],
            "in_progress": [],
            "transfer": [],
            "ap_credits": [],
            "unreadable": [],
            "unclear": [],
            "cs_completed_count": 0,
            "sources": [],
        }

    parts = [parse_document(document) for document in documents]
    unreadable = [part["unreadable"] for part in parts if part.get("unreadable")]
    completed = _dedupe([row for part in parts for row in part["completed"]])
    in_progress = _dedupe([row for part in parts for row in part["in_progress"]])
    ap_credits = _dedupe([row for part in parts for row in part["ap_credits"]])
    transfer = _dedupe([row for part in parts for row in part["transfer"]])
    majors = [part["major"] for part in parts if part.get("major")]
    names = [part["student_name"] for part in parts if part.get("student_name")]
    years = [part["catalog_year"] for part in parts if part.get("catalog_year")]
    unique_majors = list(dict.fromkeys(majors))
    unclear = [row for part in parts for row in part["unclear"]]
    if len(unique_majors) > 1:
        unclear.append(
            {
                "detail": f"The documents name more than one major ({', '.join(unique_majors)}). I did not pick one.",
                "source": "document comparison",
            }
        )

    useful = bool(completed or in_progress or transfer or any(part["remaining_stated"] for part in parts))
    cs_completed = [row for row in completed if row["course_id"].startswith("CS ")]
    confidence_values = [part["confidence"] for part in parts if not part.get("unreadable")]
    confidence = min(confidence_values) if confidence_values else 0.2
    if unreadable and useful:
        confidence = min(confidence, 0.8)

    facts = {
        "ok": useful,
        "error": None if useful else (unreadable[0]["reason"] if unreadable else "I couldn't find any courses in those files."),
        "confidence": confidence,
        "student_name": names[0] if names else None,
        "major": unique_majors[0] if len(unique_majors) == 1 else None,
        "major_conflict": len(unique_majors) > 1,
        "catalog_year": years[0] if years else None,
        "completed": completed,
        "in_progress": in_progress,
        "transfer": transfer,
        "ap_credits": ap_credits,
        "ge_satisfied": list(dict.fromkeys(area for part in parts for area in part["ge_satisfied"])),
        "ge_in_progress": list(dict.fromkeys(area for part in parts for area in part["ge_in_progress"])),
        "ge_remaining": list(dict.fromkeys(area for part in parts for area in part["ge_remaining"])),
        "remaining_stated": _dedupe_requirements(parts),
        "ambiguous_stated": [row for part in parts for row in part["ambiguous_stated"]],
        "unclear": unclear,
        "roadmap": [row for part in parts for row in part["roadmap"]],
        "unreadable": unreadable,
        "sources": [part["name"] for part in parts],
        "cs_completed_count": len(cs_completed),
        "cs_completed": [row["course_id"] for row in cs_completed],
    }
    return facts


def _dedupe_requirements(parts: list[dict]) -> list[dict]:
    found = {}
    for part in parts:
        for row in part["remaining_stated"]:
            found.setdefault(row["course_id"], row)
    return [found[key] for key in sorted(found, key=course_sort_key)]
