from uagents import Model


class AgentTask(Model):
    request_id: str
    session_id: str
    task: str
    payload_json: str


class AgentResult(Model):
    request_id: str
    session_id: str
    agent: str
    task: str
    ok: bool
    error: str = ""
    payload_json: str = "{}"
    confidence: float = 0
