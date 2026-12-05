"""Load a published SJSU term into the local SQLite schedule database.

    python -m spartanplan.ingest
    python -m spartanplan.ingest "Fall 2026"
"""

import sys

from spartanplan.schedule_db import database_path, term_count
from spartanplan.schedule_feed import fetch_and_store, schedule_urls


def refresh_term(term: str) -> int:
    """Download one term with BeautifulSoup and replace its SQLite rows."""
    return len(fetch_and_store(term))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    term = args[0] if args else "Spring 2027"
    count = refresh_term(term)
    if not count:
        urls = ", ".join(schedule_urls(term)) or "(unrecognized term)"
        print(f"No sections stored for {term}. Tried {urls}.")
        return 1
    print(f"Stored {term_count(term)} sections for {term} in {database_path()}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
