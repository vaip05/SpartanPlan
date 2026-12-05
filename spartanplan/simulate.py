"""Run the coordinator loop in-process. Tests and the terminal demo use this.

The web app uses the same decisions, but the calls travel as uAgents messages.
"""

from spartanplan.brain import build_payload, reduce
from spartanplan.handlers import handle_task


def drive(state: dict, event: dict, limit: int = 48) -> dict:
    pending = [event]
    while pending and limit:
        limit -= 1
        current = pending.pop(0)
        actions = reduce(state, current)
        calls = [action for action in actions if action.get("type") == "call"]
        if len(calls) > 1:
            raise RuntimeError(f"Coordinator returned more than one call: {calls}")
        if not calls:
            continue
        action = calls[0]
        result = handle_task(action["task"], build_payload(state, action))
        pending.append(
            {
                "type": "result",
                "task": action["task"],
                "agent": action["agent"],
                "ok": bool(result.get("ok", True)),
                "payload": result,
                "error": result.get("error") or "",
                "confidence": result.get("confidence") or 0,
            }
        )
    if limit <= 0 and pending:
        raise RuntimeError("Coordinator did not settle")
    return state
