"""SQLite store for the published SJSU class schedule.

Requests read this database. The schedule website is contacted only by the
ingest step when a term is not already stored.
"""

import json
import sqlite3
from pathlib import Path

import pandas as pd

from spartanplan.config import DATA_DIR

COLUMNS = ("term", "class_number", "course_id", "source", "payload")


def database_path(path: Path | None = None) -> Path:
    return path or (DATA_DIR / "sjsu.sqlite")


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = database_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sections (
            term TEXT NOT NULL,
            class_number TEXT NOT NULL,
            course_id TEXT NOT NULL,
            source TEXT,
            payload TEXT NOT NULL,
            PRIMARY KEY (term, class_number)
        )
        """
    )
    connection.execute("CREATE INDEX IF NOT EXISTS idx_sections_course ON sections(term, course_id)")
    return connection


def replace_term(term: str, rows: list[dict], source: str = "", path: Path | None = None) -> int:
    frame = pd.DataFrame(
        [
            {
                "term": term,
                "class_number": str(row["class_number"]),
                "course_id": row["course_id"],
                "source": row.get("source") or source,
                "payload": json.dumps(row),
            }
            for row in rows
        ],
        columns=list(COLUMNS),
    ).drop_duplicates(subset=["term", "class_number"], keep="first")
    connection = connect(path)
    try:
        connection.execute("DELETE FROM sections WHERE term = ?", (term,))
        if not frame.empty:
            frame.to_sql("sections", connection, if_exists="append", index=False)
        connection.commit()
    finally:
        connection.close()
    return len(frame)


def read_term(term: str, course_ids: list[str] | None = None, path: Path | None = None) -> list[dict]:
    query = "SELECT payload FROM sections WHERE term = ?"
    parameters: list = [term]
    if course_ids is not None:
        if not course_ids:
            return []
        marks = ",".join("?" for _ in course_ids)
        query += f" AND course_id IN ({marks})"
        parameters.extend(course_ids)
    query += " ORDER BY course_id, class_number"
    connection = connect(path)
    try:
        stored = connection.execute(query, parameters).fetchall()
    finally:
        connection.close()
    rows = []
    for record in stored:
        row = json.loads(record["payload"])
        row["class_number"] = str(row["class_number"])
        row["term"] = term
        rows.append(row)
    return rows


def term_count(term: str, path: Path | None = None) -> int:
    connection = connect(path)
    try:
        row = connection.execute("SELECT COUNT(*) AS n FROM sections WHERE term = ?", (term,)).fetchone()
        return int(row["n"])
    finally:
        connection.close()
