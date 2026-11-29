"""Minimal Agent-to-Agent (A2A) protocol implementation.

Follows the shape of Google's A2A spec: every agent publishes an Agent Card (name, skills,
endpoint), and agents talk through JSON-RPC 2.0 `tasks/send` requests carrying a Message made of
Parts; the callee answers with a Task whose status is completed/failed and whose Artifacts hold
the result. Agents run in-process through the bus (fast), and the same messages are served over
HTTP at /a2a/{agent} so external agents can call them.
"""
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, Field


class Skill(BaseModel):
    id: str
    name: str
    description: str


class AgentCard(BaseModel):
    name: str
    description: str
    version: str = "1.0.0"
    url: str
    tier: str | None = None
    capabilities: dict[str, bool] = {"streaming": False, "pushNotifications": False}
    defaultInputModes: list[str] = ["application/json"]
    defaultOutputModes: list[str] = ["application/json"]
    skills: list[Skill]


class Part(BaseModel):
    type: str = "data"
    data: dict[str, Any] | None = None
    text: str | None = None


class Message(BaseModel):
    role: str = "agent"
    parts: list[Part]


class TaskSendParams(BaseModel):
    id: str = Field(default_factory=lambda: f"task-{uuid.uuid4().hex[:10]}")
    sessionId: str | None = None
    skill: str
    from_agent: str = "external"
    message: Message


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    method: str = "tasks/send"
    params: TaskSendParams


class Artifact(BaseModel):
    name: str
    parts: list[Part]


class TaskStatus(BaseModel):
    state: str  # submitted | working | completed | failed | input-required
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="milliseconds"))
    message: str | None = None


class Task(BaseModel):
    id: str
    sessionId: str | None = None
    status: TaskStatus
    artifacts: list[Artifact] = []


class A2AAgent:
    card: AgentCard

    def __init__(self):
        self.handlers: dict[str, Callable[[dict], dict]] = {}

    def handle(self, params: TaskSendParams) -> Task:
        data: dict = {}
        for p in params.message.parts:
            if p.data:
                data.update(p.data)
            if p.text:
                data.setdefault("text", p.text)
        fn = self.handlers.get(params.skill)
        if fn is None:
            return Task(id=params.id, sessionId=params.sessionId, status=TaskStatus(state="failed", message=f"unknown skill {params.skill}"))
        try:
            result = fn(data)
            return Task(id=params.id, sessionId=params.sessionId, status=TaskStatus(state="completed"),
                        artifacts=[Artifact(name=f"{params.skill}-result", parts=[Part(data=result)])])
        except Exception as e:  # agent failures are reported, never raised across the bus
            return Task(id=params.id, sessionId=params.sessionId, status=TaskStatus(state="failed", message=f"{e.__class__.__name__}: {e}"))


class A2ABus:
    """In-process transport that records every request/response for the UI trace."""

    def __init__(self):
        self.agents: dict[str, A2AAgent] = {}

    def register(self, agent: A2AAgent) -> None:
        self.agents[agent.card.name] = agent

    def send(self, trace: list, session: str, from_agent: str, to_agent: str, skill: str, data: dict) -> dict:
        req = JsonRpcRequest(params=TaskSendParams(sessionId=session, skill=skill, from_agent=from_agent,
                                                   message=Message(role="agent", parts=[Part(data=data)])))
        t = time.perf_counter()
        task = self.agents[to_agent].handle(req.params)
        ms = round((time.perf_counter() - t) * 1000, 1)
        result = task.artifacts[0].parts[0].data if task.artifacts else {}
        trace.append({"seq": len(trace) + 1, "from": from_agent, "to": to_agent, "skill": skill, "task_id": task.id,
                      "state": task.status.state, "latency_ms": ms, "request": _preview(data),
                      "response": _preview(result) if task.status.state == "completed" else task.status.message,
                      "envelope": {"jsonrpc": "2.0", "id": req.id, "method": req.method,
                                   "params": {"id": task.id, "sessionId": session, "skill": skill}}})
        if task.status.state != "completed":
            raise RuntimeError(f"{to_agent}.{skill} failed: {task.status.message}")
        return result


def _preview(d: Any, n: int = 240) -> Any:
    if isinstance(d, dict):
        return {k: (str(v)[:n] + "..." if len(str(v)) > n else v) for k, v in list(d.items())[:12]}
    return str(d)[:n]
