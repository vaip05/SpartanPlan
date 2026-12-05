"""Fetch.ai message protocol shared by the SpartanPlan bureau.

CoordinatorAgent sends AgentTask. Each specialist replies with AgentResult.
Both models are uAgents models, so the bureau delivers them with ctx.send.
"""

from uagents import Protocol

PROTOCOL_NAME = "spartanplan"
PROTOCOL_VERSION = "1.0.0"


def new_protocol() -> Protocol:
    return Protocol(name=PROTOCOL_NAME, version=PROTOCOL_VERSION)
