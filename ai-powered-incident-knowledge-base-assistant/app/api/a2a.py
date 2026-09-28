"""A2A endpoints: agent discovery (Agent Cards) and JSON-RPC `tasks/send` for each agent."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.agents.a2a import JsonRpcRequest
from app.core.security import rate_limiter
from app.engine import get_engine
from app.workspace.deps import get_principal

public = APIRouter(tags=["a2a"])
router = APIRouter(prefix="/a2a", tags=["a2a"], dependencies=[Depends(get_principal), Depends(rate_limiter)])


@public.get("/.well-known/agent.json", summary="A2A Agent Card of the orchestrator")
async def agent_card():
    return get_engine().orchestrator.card.model_dump()


@router.get("/agents", summary="All agent cards")
async def agents():
    return get_engine().orchestrator.cards()


@router.post("/{agent_name}", summary="JSON-RPC 2.0 tasks/send to an agent")
async def send(agent_name: str, req: JsonRpcRequest):
    orch = get_engine().orchestrator
    if req.method != "tasks/send":
        return {"jsonrpc": "2.0", "id": req.id, "error": {"code": -32601, "message": "Method not found"}}
    if agent_name == "incident-commander" and req.params.skill == "run_workflow":
        data = {k: v for p in req.params.message.parts for k, v in (p.data or {}).items()}
        result = await run_in_threadpool(orch.run, data.get("text", ""), data.get("environment", "Production"),
                                         bool(data.get("l1_attempt_failed", False)))
        return {"jsonrpc": "2.0", "id": req.id, "result": {"id": req.params.id, "status": {"state": "completed"},
                                                           "artifacts": [{"name": "workflow", "parts": [{"type": "data", "data": result}]}]}}
    agent = orch.bus.agents.get(agent_name)
    if agent is None:
        raise HTTPException(404, f"Unknown agent {agent_name}")
    task = await run_in_threadpool(agent.handle, req.params)
    return {"jsonrpc": "2.0", "id": req.id, "result": task.model_dump(mode="json")}
