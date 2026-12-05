import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from uagents import Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    MetadataContent,
    ResourceContent,
    StartSessionContent,
    TextContent,
    chat_protocol_spec,
)
from uagents_core.storage import ExternalStorage

from spartanplan.agents.build import build_agent
from spartanplan.agents.specialists import BY_TASK
from spartanplan.attachments import describe_resource, document_from_bytes, read_chat_attachment, storage_url
from spartanplan.brain import build_payload, new_session, reduce
from spartanplan.bridge import drain
from spartanplan.chat_commands import parse_chat_command, preferences_for, schedule_id_for_rank
from spartanplan.chat_voice import approval_card_metadata, render_chat, schedule_card_metadata
from spartanplan.config import (
    BUREAU_PORT,
    CART_TIMEOUT_SECONDS,
    COORDINATOR_SEED,
    TASK_TIMEOUT_SECONDS,
    USE_MAILBOX,
    WEB_PORT,
)
from spartanplan.documents import load_sample_documents
from spartanplan.memory import get as load_session
from spartanplan.memory import pending_states, save
from spartanplan.models import AgentResult, AgentTask
from spartanplan.protocol import new_protocol

log = logging.getLogger("spartanplan.coordinator")
ROOT = Path(__file__).resolve().parents[2]

agent = build_agent(
    name="SpartanPlan",
    handle="spartanplan",
    description="SJSU course planning that stops at the one.SJSU shopping cart.",
    readme_path=str(ROOT / "README.md"),
    seed=COORDINATOR_SEED,
    port=BUREAU_PORT,
    mailbox=USE_MAILBOX,
    network="testnet",
    publish_agent_details=USE_MAILBOX,
)
chat = Protocol(spec=chat_protocol_spec)
plan_protocol = new_protocol()

WELCOME = (
    "SpartanPlan stops at the shopping cart. "
    "Say **plan demo** for Maya Chen in browser mode (Spring 2027). "
    "Name another semester with **plan demo Fall 2026**. "
    "Then **select 1** and **approve**. "
    "After you sign in, I open the enrollment shopping cart and click that semester. "
    "I never ask for your password and I never click Finish Enrolling. "
    f"The same controls are at http://127.0.0.1:{WEB_PORT}."
)


def text_message(text: str, done: bool = False, metadata: dict[str, str] | None = None) -> ChatMessage:
    content: list = [TextContent(type="text", text=text)]
    if metadata:
        content.append(MetadataContent(metadata=metadata))
    if done:
        content.append(EndSessionContent(type="end-session"))
    return ChatMessage(timestamp=datetime.now(timezone.utc), msg_id=uuid4(), content=content)


def attachment_metadata() -> ChatMessage:
    return ChatMessage(
        timestamp=datetime.now(timezone.utc),
        msg_id=uuid4(),
        content=[MetadataContent(metadata={"attachments": "true"})],
    )


async def _rank_before_reply(state: dict) -> None:
    """Rank in this turn so the chat can list the schedules in the same message."""
    from spartanplan.handlers import handle_task

    action = {"task": "rank_schedules", "agent": "ScheduleRankingAgent"}
    payload = build_payload(state, action)
    result = await asyncio.to_thread(handle_task, action["task"], payload)
    reduce(
        state,
        {
            "type": "result",
            "task": action["task"],
            "agent": action["agent"],
            "ok": bool(result.get("ok", True)),
            "payload": result,
            "error": result.get("error") or "",
            "confidence": result.get("confidence") or 0,
        },
    )


async def perform(ctx: Context, state: dict, actions: list[dict]) -> None:
    session_id = state["id"]
    calls = [action for action in actions if action.get("type") == "call"]
    if len(calls) > 1:
        log.error("Coordinator produced multiple calls for %s", session_id)
        calls = calls[:1]
    if calls and calls[0].get("task") == "rank_schedules":
        await _rank_before_reply(state)
        calls = []
    if calls:
        await dispatch(ctx, state, calls[0])
    else:
        state["pending_task"] = None
        state["pending_request"] = None
        state.pop("pending_since", None)
        save(state)
    await flush_chat(ctx, session_id)


async def dispatch(ctx: Context, state: dict, action: dict) -> None:
    request_id = str(uuid4())
    state["pending_task"] = action["task"]
    state["pending_request"] = request_id
    state["pending_since"] = time.monotonic()
    payload = build_payload(state, action)
    save(state)
    target = BY_TASK[action["task"]]
    log.info("route %s %s -> %s", state["id"], action["task"], action["agent"])
    await ctx.send(
        target.address,
        AgentTask(
            request_id=request_id,
            session_id=state["id"],
            task=action["task"],
            payload_json=json.dumps(payload),
        ),
    )


_QUIET_TASKS = {
    "document_read",
    "degree_audit",
    "catalog_search",
    "search_sections",
    "check_prereqs",
    "plan_schedules",
    "rank_schedules",
}


async def flush_chat(ctx: Context, session_id: str) -> None:
    state = load_session(session_id)
    if not state or not state.get("chat_user"):
        return
    # Hold the status lines until the schedules are ready, then send one reply.
    if state.get("pending_task") in _QUIET_TASKS:
        state["chat_cursor"] = len(state.get("timeline") or [])
        save(state)
        return
    cursor = state.get("chat_cursor") or 0
    fresh = (state.get("timeline") or [])[cursor:]
    if not fresh:
        return
    state["chat_cursor"] = len(state["timeline"])
    save(state)
    spoken = render_chat(state, fresh)
    if not spoken:
        return
    metadata = None
    if "Say select" in spoken and state.get("schedules"):
        metadata = schedule_card_metadata(state["schedules"])
    elif "Say approve" in spoken:
        metadata = approval_card_metadata()
    await ctx.send(
        state["chat_user"],
        text_message(spoken, done=False if metadata else not state.get("pending_task"), metadata=metadata),
    )


async def handle_job(ctx: Context, job: dict) -> None:
    kind = job.get("type")
    try:
        if kind == "plan":
            state = load_session(job["session_id"])
            if state is None:
                return
            if job.get("sender"):
                state["chat_user"] = job["sender"]
            actions = reduce(
                state,
                {
                    "type": "start",
                    "documents": state.get("documents") or [],
                    "preferences": state.get("preferences") or {},
                    "mode": state.get("mode") or "mock",
                },
            )
            await perform(ctx, state, actions)
            return
        if kind == "simulate_close":
            from spartanplan.catalog import close_section

            close_section(str(job["class_number"]))
            state = load_session(job["session_id"])
            if state is None:
                return
            actions = reduce(
                state,
                {
                    "type": "monitor_request",
                    "reason": (
                        f"Demo schedule change: class {job['class_number']} is now closed. "
                        "CoordinatorAgent asked MonitoringAgent to recheck."
                    ),
                },
            )
            await perform(ctx, state, actions)
            return
        state = load_session(job.get("session_id") or "")
        if state is None:
            return
        if job.get("sender"):
            state["chat_user"] = job["sender"]
        if kind == "select":
            event = {"type": "select", "schedule_id": job.get("schedule_id")}
        elif kind == "approve":
            event = {
                "type": "approve",
                "confirmed": bool(job.get("confirmed")),
                "class_numbers": job.get("class_numbers") or [],
                "mode": job.get("mode"),
            }
        elif kind == "message":
            event = {"type": "user", "text": job.get("text") or ""}
        elif kind == "monitor":
            event = {"type": "monitor_request"}
        else:
            return
        actions = reduce(state, event)
        await perform(ctx, state, actions)
    except Exception:
        log.exception("Job failed: %s", kind)


def _pending_timeout_seconds(task: str | None) -> float:
    # Browser cart waits for manual MySJSU login + Duo MFA.
    if task == "place_cart":
        return CART_TIMEOUT_SECONDS
    return TASK_TIMEOUT_SECONDS


@agent.on_interval(period=0.4)
async def pump(ctx: Context):
    for job in drain():
        await handle_job(ctx, job)
    now = time.monotonic()
    for snapshot in pending_states():
        limit = _pending_timeout_seconds(snapshot.get("pending_task"))
        since = snapshot.get("pending_since") or now
        if now - since < limit:
            continue
        current = load_session(snapshot["id"])
        if current is None or current.get("pending_request") != snapshot.get("pending_request"):
            continue
        current_limit = _pending_timeout_seconds(current.get("pending_task"))
        if not current.get("pending_since") or now - current["pending_since"] < current_limit:
            continue
        log.warning("timeout %s %s", current["id"], current.get("pending_task"))
        actions = reduce(current, {"type": "timeout"})
        await perform(ctx, current, actions)


@plan_protocol.on_message(AgentResult, replies=AgentTask)
async def on_result(ctx: Context, sender: str, msg: AgentResult):
    state = load_session(msg.session_id)
    if state is None or state.get("pending_request") != msg.request_id:
        log.info("ignored stale result %s %s", msg.task, msg.request_id)
        return
    try:
        payload = json.loads(msg.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {"ok": False, "error": "Specialist returned invalid JSON."}
    log.info("result %s %s ok=%s", msg.session_id, msg.task, msg.ok)
    actions = reduce(
        state,
        {
            "type": "result",
            "task": msg.task,
            "agent": msg.agent,
            "ok": msg.ok,
            "payload": payload,
            "error": msg.error,
            "confidence": msg.confidence,
        },
    )
    await perform(ctx, state, actions)


def _resource_entries(msg: ChatMessage) -> list[dict]:
    entries = []
    for item in msg.content:
        if not isinstance(item, ResourceContent):
            continue
        resources = item.resource if isinstance(item.resource, list) else [item.resource]
        for resource in resources:
            if resource is None:
                continue
            entries.append(
                describe_resource(str(item.resource_id), getattr(resource, "uri", "") or "", dict(resource.metadata or {}))
            )
    return entries


def _download_asset(ctx: Context, asset: str):
    storage = ExternalStorage(identity=ctx.agent.identity, storage_url=storage_url())
    return storage.download(asset)


def documents_from_chat(ctx: Context, msg: ChatMessage) -> tuple[list[dict], str | None]:
    """Download chat attachments. An error is set only when a file was attached and none could be read."""
    entries = _resource_entries(msg)
    if not entries:
        return [], None
    documents = []
    failed = []
    too_large = False
    for entry in entries:
        try:
            raw, mime = read_chat_attachment(entry, lambda asset: _download_asset(ctx, asset))
        except Exception:
            log.exception("attachment download failed for %s", entry.get("name"))
            raw, mime = None, entry.get("mime") or ""
        document = document_from_bytes(entry["name"], mime, raw)
        if document is None:
            log.warning(
                "attachment %s could not be read (mime=%s bytes=%s)",
                entry.get("name"),
                mime,
                len(raw or b""),
            )
            pdfish = mime == "application/pdf" or str(entry.get("name") or "").lower().endswith(".pdf")
            if raw and pdfish:
                too_large = True
            failed.append(entry["name"] or "that file")
            continue
        documents.append(document)
    if documents:
        return documents, None
    names = ", ".join(failed) or "that file"
    if too_large:
        return [], f"I couldn't read {names}. That PDF is too large. Export it as a text PDF and send it again."
    return [], (
        f"I couldn't download {names}. "
        f"Send the PDF once more, or upload it at http://127.0.0.1:{WEB_PORT}."
    )


async def _start_uploaded_plan(ctx: Context, sender: str, text: str, documents: list[dict]) -> None:
    preferences, mode = preferences_for(text)
    names = ", ".join(document["name"] for document in documents)
    state = new_session()
    state["documents"] = documents
    state["preferences"] = preferences
    state["mode"] = mode
    state["chat_user"] = sender
    state["phase"] = "queued"
    state["timeline"] = [
        {
            "id": 1,
            "agent": "CoordinatorAgent",
            "text": f"CoordinatorAgent queued a plan from {names}.",
            "status": "working",
            "confidence": None,
            "sources": [],
            "ts": state["created_at"],
        }
    ]
    save(state)
    ctx.storage.set(f"session:{sender}", state["id"])
    log.info("plan from upload %s files=%s", state["id"], names)
    await handle_job(ctx, {"type": "plan", "session_id": state["id"], "sender": sender})


@chat.on_message(ChatMessage)
async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id))
    parts = []
    started = False
    for item in msg.content:
        if isinstance(item, StartSessionContent):
            started = True
        elif isinstance(item, TextContent):
            parts.append(item.text)
    text = " ".join(parts).strip()
    log.info("chat from %s parts=%s", sender, [getattr(item, "type", type(item).__name__) for item in msg.content])
    if started:
        await ctx.send(sender, attachment_metadata())
    documents, attachment_error = documents_from_chat(ctx, msg)
    if documents:
        await _start_uploaded_plan(ctx, sender, text, documents)
        return
    if attachment_error:
        await ctx.send(sender, text_message(attachment_error, done=False))
        return
    command = parse_chat_command(text)
    if command["type"] == "plan":
        state = new_session()
        state["documents"] = load_sample_documents()
        state["preferences"] = command["preferences"]
        state["mode"] = command["mode"]
        state["chat_user"] = sender
        state["phase"] = "queued"
        term = command["preferences"]["term"]
        state["timeline"] = [
            {
                "id": 1,
                "agent": "CoordinatorAgent",
                "text": f"CoordinatorAgent queued the Maya Chen demo for {term}.",
                "status": "working",
                "confidence": None,
                "sources": [],
                "ts": state["created_at"],
            }
        ]
        save(state)
        ctx.storage.set(f"session:{sender}", state["id"])
        await handle_job(ctx, {"type": "plan", "session_id": state["id"], "sender": sender})
        return
    session_id = ctx.storage.get(f"session:{sender}")
    if command["type"] == "welcome" or not isinstance(session_id, str):
        if started or text:
            await ctx.send(sender, text_message(WELCOME, done=False))
        return
    if command["type"] == "select":
        state = load_session(session_id)
        schedule_id = schedule_id_for_rank((state or {}).get("schedules"), command["rank"])
        await handle_job(
            ctx,
            {"type": "select", "session_id": session_id, "schedule_id": schedule_id, "sender": sender},
        )
        return
    if command["type"] == "approve":
        state = load_session(session_id) or {}
        numbers = (state.get("confirmation") or {}).get("class_numbers") or []
        await handle_job(
            ctx,
            {
                "type": "approve",
                "session_id": session_id,
                "confirmed": True,
                "class_numbers": numbers,
                "mode": state.get("mode") or "browser",
                "sender": sender,
            },
        )
        return
    if command["type"] == "cancel":
        await handle_job(
            ctx,
            {
                "type": "approve",
                "session_id": session_id,
                "confirmed": False,
                "class_numbers": [],
                "sender": sender,
            },
        )
        return
    if command["type"] == "monitor":
        await handle_job(ctx, {"type": "monitor", "session_id": session_id, "sender": sender})
        return
    await handle_job(ctx, {"type": "message", "session_id": session_id, "text": command["text"], "sender": sender})


@chat.on_message(ChatAcknowledgement)
async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    return


agent.include(plan_protocol)
agent.include(chat, publish_manifest=True)
