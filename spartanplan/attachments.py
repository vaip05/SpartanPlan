"""Turn an ASI:One chat attachment into a planner document.

ASI:One sends a PDF as a resource on the chat message, separate from the
caption. The planner only sees it after the bytes are downloaded and stored
the same way as a desk upload.
"""

import base64
import re
from urllib.parse import urlparse

_ASSET = re.compile(r"/assets/([^/?#]+)")
_FILE_EXT = re.compile(r"\.(pdf|txt|text|png|jpe?g|webp|gif)$", re.IGNORECASE)
_TEXT_LIMIT = 200_000
_RAW_LIMIT = 8_000_000
_B64_LIMIT = 12_000_000


def storage_url() -> str:
    """Agentverse storage base. uagents still asks for storage_endpoint, which this build does not have."""
    from uagents_core.config import AgentverseConfig

    return AgentverseConfig().storage_api


def asset_candidates(resource_id: str, uri: str) -> list[str]:
    """Asset ids to try. ASI:One often appends .pdf to the storage id."""
    found: list[str] = []

    def add(value: str) -> None:
        value = (value or "").strip().split("?")[0].split("#")[0].rstrip("/")
        if not value:
            return
        if "/" in value or value.startswith("agent-storage:"):
            value = value.split("/")[-1]
        options = [value]
        stripped = _FILE_EXT.sub("", value)
        if stripped and stripped != value:
            options = [stripped, value]
        for item in options:
            if item and item not in found:
                found.append(item)

    uri = uri or ""
    if uri.startswith("agent-storage://"):
        add(uri)
    match = _ASSET.search(uri)
    if match:
        add(match.group(1))
    if uri.startswith(("http://", "https://")):
        add(uri)
    add(str(resource_id or ""))
    return found


def asset_id(resource_id: str, uri: str) -> str:
    candidates = asset_candidates(resource_id, uri)
    return candidates[0] if candidates else ""


def bytes_from_payload(payload) -> bytes | None:
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if not isinstance(payload, dict):
        return None
    raw = payload.get("contents")
    if raw in (None, ""):
        raw = payload.get("content")
    if raw in (None, ""):
        raw = payload.get("data")
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw)
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return base64.b64decode(raw)
    except Exception:
        return raw.encode("utf-8", errors="replace")


def document_from_bytes(name: str, mime: str, raw: bytes | None) -> dict | None:
    if not raw:
        return None
    mime = (mime or "application/octet-stream").split(";")[0].strip().lower()
    name = " ".join((name or "upload").split())[:160] or "upload"
    if mime.startswith("text/") or name.lower().endswith(".txt"):
        return {
            "name": name,
            "mime": mime if mime.startswith("text/") else "text/plain",
            "text": raw.decode("utf-8", errors="replace")[:_TEXT_LIMIT],
        }
    if mime == "application/pdf" or name.lower().endswith(".pdf"):
        encoded = base64.b64encode(raw).decode()
        if len(encoded) > _B64_LIMIT:
            return None
        return {"name": name if name.lower().endswith(".pdf") else f"{name}.pdf", "mime": "application/pdf", "b64": encoded}
    if raw.startswith(b"%PDF"):
        encoded = base64.b64encode(raw).decode()
        if len(encoded) > _B64_LIMIT:
            return None
        pdf_name = name if name.lower().endswith(".pdf") else f"{name}.pdf"
        return {"name": pdf_name, "mime": "application/pdf", "b64": encoded}
    return None


def _mime_for(mime: str, raw: bytes) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if raw.startswith(b"%PDF"):
        return "application/pdf"
    return mime


def _http_get(uri: str) -> tuple[bytes, str] | None:
    parsed = urlparse(uri or "")
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    import requests

    try:
        response = requests.get(uri, timeout=20)
    except Exception:
        return None
    if response.status_code != 200 or not response.content or len(response.content) > _RAW_LIMIT:
        return None
    ctype = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if "json" in ctype or response.content[:1] == b"{":
        try:
            payload = response.json()
        except Exception:
            payload = None
        raw = bytes_from_payload(payload)
        if raw and len(raw) <= _RAW_LIMIT:
            remote = ctype
            if isinstance(payload, dict) and payload.get("mime_type"):
                remote = str(payload.get("mime_type") or remote)
            return raw, remote
    if ctype in {"text/html", "application/xhtml+xml"}:
        return None
    return response.content, ctype


def read_chat_attachment(entry: dict, storage_download, http_get=None) -> tuple[bytes | None, str]:
    """Download a chat PDF. Storage ids are tried first, then an https URI from ASI:One."""
    mime = entry.get("mime") or ""
    uri = entry.get("uri") or ""
    for asset in asset_candidates(entry.get("resource_id") or "", uri):
        try:
            payload = storage_download(asset)
        except Exception:
            continue
        raw = bytes_from_payload(payload)
        if not raw:
            continue
        if isinstance(payload, dict) and payload.get("mime_type"):
            mime = str(payload.get("mime_type") or mime)
        return raw, _mime_for(mime, raw)
    fetched = (http_get or _http_get)(uri)
    if not fetched:
        return None, mime
    raw, remote_mime = fetched
    return raw, _mime_for(remote_mime or mime, raw)


def describe_resource(resource_id: str, uri: str, metadata: dict | None) -> dict:
    meta = metadata or {}
    mime = str(meta.get("mime_type") or meta.get("mime") or "")
    name = str(meta.get("filename") or meta.get("file_name") or meta.get("name") or "")
    if not name:
        tail = (uri or "").rstrip("/").split("/")[-1]
        if "." in tail and not tail.startswith("agent-storage"):
            name = tail
    if not name:
        name = "transcript.pdf" if "pdf" in mime else "upload"
    return {
        "resource_id": str(resource_id or ""),
        "uri": uri or "",
        "mime": mime,
        "name": name[:160],
        "asset_id": asset_id(str(resource_id or ""), uri or ""),
    }
