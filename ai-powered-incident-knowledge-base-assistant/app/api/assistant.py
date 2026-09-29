"""Incident Copilot chat API (engineers and admins; answers are scoped to the caller's role)."""
from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.assistant.copilot import SUGGEST, get_copilot
from app.core.security import rate_limiter
from app.workspace.deps import Principal, get_principal

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"], dependencies=[Depends(rate_limiter)])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str = Field("default", max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/chat", summary="Ask the Copilot (intent classification -> LangGraph dialogue -> live tools)")
async def chat(req: ChatRequest, p: Principal = Depends(get_principal)):
    user = {"username": p.username, "role": p.role, "tier": p.tier, "full_name": p.full_name}
    return await run_in_threadpool(get_copilot().chat, req.message, user, req.thread_id)


@router.get("/suggestions", summary="Role-based starter prompts")
async def suggestions(p: Principal = Depends(get_principal)):
    return {"role": p.role, "suggestions": SUGGEST.get(p.role, SUGGEST["engineer"])}
