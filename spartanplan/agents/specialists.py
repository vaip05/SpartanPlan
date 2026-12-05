import asyncio
import json
import logging

from uagents import Context

from spartanplan.agents.build import build_agent
from spartanplan.protocol import new_protocol

from spartanplan.config import (
    CART_SEED,
    CART_TIMEOUT_SECONDS,
    CATALOG_SEED,
    DEGREE_AUDIT_SEED,
    DOCUMENT_READER_SEED,
    MONITOR_SEED,
    PLANNER_SEED,
    PREREQ_SEED,
    RANKER_SEED,
    SECTION_SEED,
    STEP_DELAY_SECONDS,
    TASK_TIMEOUT_SECONDS,
)
from spartanplan.handlers import handle_task
from spartanplan.models import AgentResult, AgentTask

log = logging.getLogger("spartanplan.agent")

SPECS = [
    ("DocumentReaderAgent", "spartanplan-document-reader", DOCUMENT_READER_SEED, ["document_read"]),
    ("DegreeAuditAgent", "spartanplan-degree-audit", DEGREE_AUDIT_SEED, ["degree_audit"]),
    ("CatalogSearchAgent", "spartanplan-catalog", CATALOG_SEED, ["catalog_search"]),
    ("CurrentClassSearchAgent", "spartanplan-sections", SECTION_SEED, ["search_sections", "verify_sections"]),
    ("PrerequisiteCheckerAgent", "spartanplan-prereqs", PREREQ_SEED, ["check_prereqs"]),
    ("SchedulePlannerAgent", "spartanplan-planner", PLANNER_SEED, ["plan_schedules", "repair_schedule"]),
    ("ScheduleRankingAgent", "spartanplan-ranker", RANKER_SEED, ["rank_schedules"]),
    ("EnrollmentCartAgent", "spartanplan-cart", CART_SEED, ["place_cart"]),
    ("MonitoringAgent", "spartanplan-monitor", MONITOR_SEED, ["monitor"]),
]


def _make(display: str, slug: str, seed: str, tasks: list[str]) -> Agent:
    agent = build_agent(name=slug, seed=seed, enable_agent_inspector=False)
    protocol = new_protocol()
    accepted = set(tasks)

    @protocol.on_message(AgentTask, replies=AgentResult)
    async def handle(ctx: Context, sender: str, msg: AgentTask):
        if msg.task not in accepted:
            return
        if STEP_DELAY_SECONDS > 0:
            await asyncio.sleep(STEP_DELAY_SECONDS)
        log.info("%s start %s session=%s", display, msg.task, msg.session_id)
        try:
            payload = json.loads(msg.payload_json or "{}")
            # Browser cart waits for manual MySJSU login + Duo MFA.
            timeout = CART_TIMEOUT_SECONDS if msg.task == "place_cart" else TASK_TIMEOUT_SECONDS
            result = await asyncio.wait_for(
                asyncio.to_thread(handle_task, msg.task, payload),
                timeout=timeout,
            )
            ok = bool(result.get("ok", True))
            error = result.get("error") or ""
            confidence = float(result.get("confidence") or 0)
            body = json.dumps(result)
        except Exception as exc:
            log.exception("%s failed on %s", display, msg.task)
            ok = False
            error = str(exc)
            confidence = 0.0
            body = "{}"
        await ctx.send(
            sender,
            AgentResult(
                request_id=msg.request_id,
                session_id=msg.session_id,
                agent=display,
                task=msg.task,
                ok=ok,
                error=error,
                payload_json=body,
                confidence=confidence,
            ),
        )

    agent.include(protocol)
    return agent


AGENTS = {display: _make(display, slug, seed, tasks) for display, slug, seed, tasks in SPECS}
BY_TASK = {task: AGENTS[display] for display, _slug, _seed, tasks in SPECS for task in tasks}
