import copy
import json
import threading
from pathlib import Path

from spartanplan.config import DATA_DIR

_LOCK = threading.Lock()
_CACHE: dict[str, dict] = {}


def _dir() -> Path:
    path = DATA_DIR / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(session_id: str) -> Path:
    safe = "".join(ch for ch in session_id if ch.isalnum() or ch in "-_")
    return _dir() / f"{safe}.json"


def save(state: dict) -> None:
    with _LOCK:
        _CACHE[state["id"]] = copy.deepcopy(state)
        disk = copy.deepcopy(state)
        disk.pop("pending_since", None)
        _path(state["id"]).write_text(json.dumps(disk, indent=2), encoding="utf-8")


def get(session_id: str) -> dict | None:
    with _LOCK:
        if session_id in _CACHE:
            return copy.deepcopy(_CACHE[session_id])
        path = _path(session_id)
        if not path.exists():
            return None
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("pending_task"):
            state["pending_task"] = None
            state["pending_request"] = None
            state["phase"] = "blocked"
            state.setdefault("timeline", []).append(
                {
                    "id": len(state.get("timeline") or []) + 1,
                    "agent": "CoordinatorAgent",
                    "text": "The planner restarted while a step was in progress. Your documents are still here. Plan again. Nothing was enrolled.",
                    "status": "warn",
                    "confidence": 1,
                    "sources": [],
                    "ts": state.get("updated_at"),
                }
            )
        _CACHE[session_id] = state
        return copy.deepcopy(state)


def pending_states() -> list[dict]:
    with _LOCK:
        return [copy.deepcopy(state) for state in _CACHE.values() if state.get("pending_task") and state.get("pending_since")]


def list_sessions() -> list[dict]:
    with _LOCK:
        rows = []
        for path in sorted(_dir().glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            rows.append(
                {
                    "id": state.get("id"),
                    "student_name": state.get("student_name"),
                    "major": state.get("major"),
                    "phase": state.get("phase"),
                    "updated_at": state.get("updated_at"),
                    "term": (state.get("preferences") or {}).get("term"),
                }
            )
        return rows[:20]
