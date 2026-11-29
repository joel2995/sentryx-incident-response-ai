"""Rex API - the ResolveX incident troubleshooter (engineers L1-L3 and admins; answers scoped to the caller)."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.assistant.rex import get_rex
from app.core.security import rate_limiter
from app.workspace.deps import Principal, get_principal, get_workspace, require_admin

router = APIRouter(prefix="/api/v1/rex", tags=["rex"], dependencies=[Depends(rate_limiter)])
ACTIONS = ("answer", "worked", "failed", "skip", "escalate", "resolve_ticket", "article", "problem_record", "summary", "restart")


class Start(BaseModel):
    message: str | None = Field(None, max_length=2000)


class Turn(BaseModel):
    text: str | None = Field(None, max_length=2000)
    action: str | None = Field(None, pattern="^(" + "|".join(ACTIONS) + ")$")
    value: str | None = Field(None, max_length=200)


def _user(p: Principal) -> dict:
    return {"username": p.username, "role": p.role, "tier": p.tier, "full_name": p.full_name}


def _conv_or_404(cid: int, p: Principal) -> dict:
    conv = get_rex().store.get(cid)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    if not conv.get("ticket_id") and conv["owner"] != p.username and not p.is_admin:  # ticket conversations are shared by all tiers
        raise HTTPException(403, "Not your conversation")
    return conv


@router.post("/conversations", summary="Start a troubleshooting conversation (optionally with the first message)")
async def start(req: Start, p: Principal = Depends(get_principal)):
    return await run_in_threadpool(get_rex().start, _user(p), req.message)


@router.get("/conversations", summary="My recent conversations")
async def mine(p: Principal = Depends(get_principal)):
    return get_rex().store.recent(p.username)


@router.get("/conversations/{cid}", summary="A conversation with its state (candidates, steps tried) and messages")
async def get(cid: int, p: Principal = Depends(get_principal)):
    return get_rex().view(_conv_or_404(cid, p))


@router.post("/conversations/{cid}/turn", summary="Send a message or a button action (worked / failed / escalate / ...)")
async def turn(cid: int, req: Turn, p: Principal = Depends(get_principal)):
    _conv_or_404(cid, p)
    if not (req.text or req.action):
        raise HTTPException(422, "Provide text or an action")
    return await run_in_threadpool(get_rex().turn, cid, _user(p), req.text, req.action, req.value)


@router.get("/tickets/{tid}", summary="The conversation that travels with a ticket (started from the ticket if new)")
async def for_ticket(tid: int, p: Principal = Depends(get_principal)):
    if not get_workspace().get_ticket(tid):
        raise HTTPException(404, "Ticket not found")
    return await run_in_threadpool(get_rex().open_for_ticket, tid, _user(p))


@router.get("/gaps", summary="Conversations Rex could not close - candidates for new knowledge (admin)",
            dependencies=[Depends(require_admin)])
async def gaps():
    return get_rex().store.unresolved()
