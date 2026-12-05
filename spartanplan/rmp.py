"""Rate My Professors scores for San José State instructors.

The public search is school 881. A score is returned only when the last name
matches and the first name either matches or is the only person with that last name.
"""

from __future__ import annotations

import json
import threading
import urllib.request

SCHOOL_ID = "U2Nob29sLTg4MQ=="
ENDPOINT = "https://www.ratemyprofessors.com/graphql"
_QUERY = """
query NewSearchTeachersQuery($text: String!, $schoolID: ID!) {
  newSearch {
    teachers(query: {text: $text, schoolID: $schoolID}, first: 8) {
      edges {
        node {
          legacyId
          firstName
          lastName
          avgRating
          numRatings
          avgDifficulty
          wouldTakeAgainPercent
          department
        }
      }
    }
  }
}
"""
_SKIP = {"staff", "tba", "to be announced"}
_cache: dict[tuple[str, str], dict | None] = {}
_lock = threading.Lock()


def split_name(instructor: str) -> tuple[str, str]:
    text = " ".join(str(instructor or "").split()).split("/")[0].strip()
    if not text or text.lower() in _SKIP:
        return "", ""
    if "," in text:
        last, rest = text.split(",", 1)
        first = rest.strip().split()[0] if rest.strip() else ""
        return first.strip(), last.strip()
    parts = text.split()
    if len(parts) == 1:
        return "", parts[0]
    return parts[0], parts[-1]


def _first_matches(wanted: str, actual: str) -> bool:
    left, right = wanted.lower(), actual.lower()
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) >= 3 and (right.startswith(left) or left.startswith(right)):
        return True
    return False


def pick(rows: list[dict], first: str, last: str) -> dict | None:
    last_name = last.lower()
    exact = [row for row in rows if str(row.get("lastName") or "").lower() == last_name and int(row.get("numRatings") or 0) > 0]
    if not exact:
        return None
    if first:
        pool = [row for row in exact if _first_matches(first, str(row.get("firstName") or ""))]
        if not pool:
            return None
    elif len(exact) == 1:
        pool = exact
    else:
        return None
    best = max(pool, key=lambda row: (int(row.get("numRatings") or 0), float(row.get("avgRating") or 0)))
    again = best.get("wouldTakeAgainPercent")
    return {
        "rating": round(float(best.get("avgRating") or 0), 1),
        "count": int(best.get("numRatings") or 0),
        "difficulty": best.get("avgDifficulty"),
        "again": round(float(again)) if again is not None else None,
        "name": f"{best.get('firstName') or ''} {best.get('lastName') or ''}".strip(),
        "department": best.get("department") or "",
        "url": f"https://www.ratemyprofessors.com/professor/{best.get('legacyId')}",
    }


def _ssl_context():
    try:
        import certifi
        import ssl

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def _search(last: str) -> list[dict]:
    payload = json.dumps({"query": _QUERY, "variables": {"text": last, "schoolID": SCHOOL_ID}}).encode()
    request = urllib.request.Request(
        ENDPOINT,
        data=payload,
        headers={
            "Authorization": "Basic dGVzdDp0ZXN0",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    kwargs = {"timeout": 8}
    context = _ssl_context()
    if context is not None:
        kwargs["context"] = context
    with urllib.request.urlopen(request, **kwargs) as response:
        body = json.loads(response.read().decode())
    edges = (((body.get("data") or {}).get("newSearch") or {}).get("teachers") or {}).get("edges") or []
    return [edge.get("node") or {} for edge in edges]


def lookup(names: list[str]) -> dict[str, dict | None]:
    found: dict[str, dict | None] = {}
    pending: dict[str, list[tuple[str, str, str]]] = {}
    for name in names:
        first, last = split_name(name)
        if not last:
            found[name] = None
            continue
        key = (first.lower(), last.lower())
        with _lock:
            if key in _cache:
                found[name] = _cache[key]
                continue
        pending.setdefault(last.lower(), []).append((name, first, last))
    for last_key, group in pending.items():
        try:
            rows = _search(group[0][2])
        except Exception:
            for name, _first, _last in group:
                found[name] = None
            continue
        for name, first, last in group:
            chosen = pick(rows, first, last)
            with _lock:
                _cache[(first.lower(), last.lower())] = chosen
            found[name] = chosen
    return found
