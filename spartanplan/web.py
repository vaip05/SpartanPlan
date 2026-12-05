"""Local web desk for SpartanPlan. It queues work; the coordinator decides who runs."""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from spartanplan.brain import new_session, public_state
from spartanplan.bridge import enqueue
from spartanplan.catalog import reset_overrides
from spartanplan.config import WEB_HOST, WEB_PORT
from spartanplan.documents import load_sample_documents
from spartanplan.memory import get as load_session
from spartanplan.memory import list_sessions, save
from spartanplan.rmp import lookup as lookup_ratings

log = logging.getLogger("spartanplan.web")
STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 2_000_000


def _queued_state(documents: list[dict], preferences: dict, mode: str) -> dict:
    state = new_session()
    state["phase"] = "queued"
    state["mode"] = mode if mode in {"mock", "browser"} else "mock"
    state["documents"] = documents
    state["preferences"] = preferences
    state["timeline"] = [
        {
            "id": 1,
            "agent": "CoordinatorAgent",
            "text": "Queued.",
            "status": "working",
            "confidence": None,
            "sources": [],
            "ts": state["created_at"],
        }
    ]
    save(state)
    enqueue({"type": "plan", "session_id": state["id"]})
    return state


def _clean_documents(raw: list) -> list[dict]:
    documents = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        documents.append(
            {
                "name": str(item.get("name") or "upload")[:160],
                "mime": str(item.get("mime") or "text/plain")[:80],
                "text": str(item.get("text") or "")[:200_000],
                "b64": str(item.get("b64") or "")[:1_500_000],
            }
        )
        if not documents[-1]["b64"]:
            documents[-1].pop("b64")
    return documents


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self._file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        if parsed.path == "/styles.css":
            self._file(STATIC / "styles.css", "text/css; charset=utf-8")
            return
        if parsed.path == "/app.js":
            self._file(STATIC / "app.js", "text/javascript; charset=utf-8")
            return
        if parsed.path == "/api/health":
            self._json({"ok": True, "service": "spartanplan"})
            return
        if parsed.path == "/api/sessions":
            self._json({"ok": True, "sessions": list_sessions()})
            return
        if parsed.path == "/api/session":
            session_id = (parse_qs(parsed.query).get("id") or [""])[0]
            state = load_session(session_id) if session_id else None
            if state is None:
                self._json({"ok": False, "error": "Unknown session."}, 404)
                return
            self._json({"ok": True, "session": public_state(state)})
            return
        self._json({"ok": False, "error": "Not found."}, 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = self._body()
        except ValueError as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
            return
        try:
            if parsed.path == "/api/plan":
                mode = body.get("mode") or "mock"
                preferences = body.get("preferences") or {}
                documents = load_sample_documents() if body.get("use_sample") else _clean_documents(body.get("documents") or [])
                if not documents:
                    self._json({"ok": False, "error": "Upload at least one document or run the sample demo."}, 400)
                    return
                state = _queued_state(documents, preferences, mode)
                self._json({"ok": True, "session": public_state(state)})
                return
            if parsed.path == "/api/rmp":
                raw = body.get("names") or []
                if isinstance(raw, str):
                    raw = [raw]
                names = []
                for name in raw[:40]:
                    text = " ".join(str(name or "").split())[:80]
                    if text and text not in names:
                        names.append(text)
                self._json({"ok": True, "ratings": lookup_ratings(names)})
                return
            session_id = body.get("session_id") or ""
            if not session_id or load_session(session_id) is None:
                self._json({"ok": False, "error": "Unknown session."}, 404)
                return
            if parsed.path == "/api/select":
                enqueue({"type": "select", "session_id": session_id, "schedule_id": body.get("schedule_id")})
            elif parsed.path == "/api/approve":
                enqueue(
                    {
                        "type": "approve",
                        "session_id": session_id,
                        "confirmed": bool(body.get("confirmed")),
                        "class_numbers": body.get("class_numbers") or [],
                        "mode": body.get("mode"),
                    }
                )
            elif parsed.path == "/api/message":
                enqueue({"type": "message", "session_id": session_id, "text": str(body.get("text") or "")[:2000]})
            elif parsed.path == "/api/monitor":
                enqueue({"type": "monitor", "session_id": session_id})
            elif parsed.path == "/api/simulate":
                class_number = str(body.get("class_number") or "")
                if not class_number:
                    self._json({"ok": False, "error": "Choose a class number to close."}, 400)
                    return
                enqueue({"type": "simulate_close", "session_id": session_id, "class_number": class_number})
            elif parsed.path == "/api/restore":
                reset_overrides()
                enqueue(
                    {
                        "type": "monitor",
                        "session_id": session_id,
                    }
                )
            else:
                self._json({"ok": False, "error": "Not found."}, 404)
                return
            state = load_session(session_id)
            self._json({"ok": True, "session": public_state(state)})
        except Exception as exc:
            log.exception("Web request failed")
            self._json({"ok": False, "error": str(exc)}, 500)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("That upload is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Send JSON.") from exc
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object.")
        return data

    def _file(self, path, content_type: str) -> None:
        if not path.exists():
            self._json({"ok": False, "error": "Missing interface file."}, 500)
            return
        payload = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


def start_web() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((WEB_HOST, WEB_PORT), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="spartanplan-web", daemon=True)
    thread.start()
    log.info("SpartanPlan web http://%s:%s", WEB_HOST, WEB_PORT)
    return server
