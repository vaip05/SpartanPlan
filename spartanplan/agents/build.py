"""Construct uAgents, retrying a flaky Fetch testnet registration query."""

import logging
import time

from uagents import Agent

log = logging.getLogger("spartanplan.agent")


def _retryable(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(
        marker in text
        for marker in ("inactiverpcerror", "invalid height", "unavailable", "statuscode.unknown")
    )


def build_agent(**kwargs) -> Agent:
    delay = 0.6
    for attempt in range(5):
        try:
            return Agent(**kwargs)
        except Exception as exc:
            if not _retryable(exc) or attempt == 4:
                raise
            log.warning(
                "Fetch network registration query failed (%s). Retrying in %.1fs.",
                type(exc).__name__,
                delay,
            )
            time.sleep(delay)
            delay = min(delay * 2, 5)
    raise RuntimeError("Fetch network registration query failed.")
