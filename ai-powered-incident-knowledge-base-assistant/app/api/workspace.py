"""Auth, IT-support tickets and the admin console API."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.guardrails import STATS as GUARDRAIL_STATS
from app.core.guardrails import mask_sensitive
from app.core.security import rate_limiter
from app.engine import get_engine
from app.events import get_bus
from app.observability import tracing
from app.workspace import service
from app.workspace.auth import ROLES, jwt_encode
from app.workspace.deps import Principal, get_principal, get_workspace, jwt_secret, login_throttle, require_admin

# ---------------------------------------------------------------- auth
auth = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


@auth.post("/login", summary="Sign in and receive a bearer token (JWT, HS256)")
async def login(req: LoginRequest):
    ws = get_workspace()
    login_throttle.check(req.username)
    user = await run_in_threadpool(ws.authenticate, req.username, req.password)
    if not user:
        login_throttle.fail(req.username)
        ws.audit(req.username, "-", "login_failed")
        raise HTTPException(401, "Invalid username or password")
    login_throttle.reset(req.username)
    ttl = get_settings().jwt_ttl_minutes * 60
    token = jwt_encode({"sub": user["username"], "role": user["role"]}, jwt_secret(), ttl)
    ws.audit(user["username"], user["role"], "login")
    return {"access_token": token, "token_type": "bearer", "expires_in": ttl, "user": user}


@auth.get("/me", summary="Current user")
async def me(p: Principal = Depends(get_principal)):
    return {"username": p.username, "role": p.role, "full_name": p.full_name, "via": p.via, "tier": p.tier}


# ---------------------------------------------------------------- tickets (engineers + admins)
tickets = APIRouter(prefix="/api/v1/tickets", tags=["tickets"], dependencies=[Depends(rate_limiter)])


class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field("", max_length=4000)
    environment: str = "Production"
    resolution: dict | None = None
    similar_incidents: list[str] | None = None


class Comment(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class StatusChange(BaseModel):
    status: Literal["open", "in_progress", "closed"]


class Assign(BaseModel):
    assignee: str


class Escalate(BaseModel):
    reason: str | None = Field(None, max_length=1000)


class Article(BaseModel):
    """A knowledge article written by a person (engineer proposal or admin-authored)."""
    title: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=4000, description="Symptoms: how the problem shows up")
    root_cause: str = Field(min_length=3, max_length=500)
    steps: list[str] = Field(min_length=1)
    category: str
    error_message: str | None = None
    workaround: str | None = None
    environment: str = "Production"
    priority: Literal["P1", "P2", "P3", "P4"] = "P3"


class Resolve(BaseModel):
    resolution_notes: str = Field(min_length=3, max_length=4000)
    root_cause: str = Field(min_length=3, max_length=500)
    steps: list[str] = Field(min_length=1)
    fix_worked: Literal["yes", "partly", "no"]
    propose_to_kb: bool = True
    error_message: str | None = None
    ci_name: str | None = None


def _ticket_or_404(tid: int, p: Principal) -> dict:
    t = get_workspace().get_ticket(tid)
    if not t:
        raise HTTPException(404, "Ticket not found")
    return t


@tickets.post("", summary="Create a ticket (auto-triaged, duplicate-checked, resolution attached)")
async def create(req: TicketCreate, p: Principal = Depends(get_principal)):
    ws = get_workspace()
    t = await run_in_threadpool(service.create_ticket, ws, p.username, req.title, req.description or req.title,
                                req.environment, req.resolution, req.similar_incidents, p.tier)
    ws.audit(p.username, p.role, "ticket_created", t["number"], {"priority": t["priority"], "duplicate_of": t["duplicate_of"]})
    return t


@tickets.get("", summary="Ticket queue: mine | my tier's queue | all")
async def list_(scope: Literal["mine", "queue", "all"] = "mine", status: list[str] | None = Query(None),
                p: Principal = Depends(get_principal)):
    ws = get_workspace()
    if scope == "queue":
        return ws.list_tickets(tier=p.tier or "L1", status=status or ["open", "in_progress", "escalated"])
    return ws.list_tickets(assignee=p.username if scope == "mine" else None, status=status)


@tickets.get("/stats", summary="Queue statistics")
async def stats(p: Principal = Depends(get_principal)):
    return get_workspace().ticket_stats()


@tickets.get("/{tid}")
async def get(tid: int, p: Principal = Depends(get_principal)):
    return _ticket_or_404(tid, p)


@tickets.post("/{tid}/comment")
async def comment(tid: int, req: Comment, p: Principal = Depends(get_principal)):
    _ticket_or_404(tid, p)
    ws = get_workspace()
    ws.add_event(tid, p.username, "comment", mask_sensitive(req.message)[0])
    return ws.get_ticket(tid)


@tickets.post("/{tid}/status")
async def change_status(tid: int, req: StatusChange, p: Principal = Depends(get_principal)):
    t = _ticket_or_404(tid, p)
    ws = get_workspace()
    ws.audit(p.username, p.role, f"ticket_{req.status}", t["number"])
    return ws.update_ticket(tid, p.username, "status", f"Status {t['status']} → {req.status}", status=req.status)


@tickets.post("/{tid}/assign")
async def assign(tid: int, req: Assign, p: Principal = Depends(get_principal)):
    t = _ticket_or_404(tid, p)
    ws = get_workspace()
    if not ws.get_user(req.assignee):
        raise HTTPException(404, f"Unknown user {req.assignee}")
    ws.audit(p.username, p.role, "ticket_assigned", t["number"], {"to": req.assignee})
    return ws.update_ticket(tid, p.username, "assigned", f"Assigned to {req.assignee}", assignee=req.assignee)


@tickets.post("/{tid}/claim", summary="Take ownership of a ticket from your tier's queue")
async def claim(tid: int, p: Principal = Depends(get_principal)):
    t = _ticket_or_404(tid, p)
    ws = get_workspace()
    ws.audit(p.username, p.role, "ticket_claimed", t["number"])
    return ws.update_ticket(tid, p.username, "assigned", f"{p.username} took ownership", assignee=p.username,
                            status="in_progress" if t["status"] in ("open", "escalated") else t["status"])


@tickets.post("/{tid}/escalate", summary="Escalate one tier (L1→L2→L3) with an agent-generated handoff packet")
async def escalate(tid: int, req: Escalate | None = None, p: Principal = Depends(get_principal)):
    t = _ticket_or_404(tid, p)
    try:
        out = await run_in_threadpool(service.escalate_ticket, get_workspace(), p.username, tid, req.reason if req else None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    get_workspace().audit(p.username, p.role, "ticket_escalated", t["number"], {"final_tier": out["support_tier"]})
    return out


@tickets.post("/{tid}/resolve", summary="Resolve; outcome feeds fix-accuracy; optionally propose as a new KB article")
async def resolve(tid: int, req: Resolve, p: Principal = Depends(get_principal)):
    t = _ticket_or_404(tid, p)
    out = await run_in_threadpool(service.resolve_ticket, get_workspace(), p.username, tid, req.resolution_notes, req.root_cause,
                                  [s.strip() for s in req.steps if s.strip()], req.fix_worked, req.propose_to_kb,
                                  req.error_message, req.ci_name)
    get_workspace().audit(p.username, p.role, "ticket_resolved", t["number"], {"fix_worked": req.fix_worked, "kb": req.propose_to_kb})
    return out


# ---------------------------------------------------------------- knowledge proposals (any signed-in user)
kb = APIRouter(prefix="/api/v1/kb", tags=["knowledge"], dependencies=[Depends(rate_limiter)])


@kb.post("/proposals", summary="Propose a new knowledge article (goes to the admin approval queue)")
async def propose(req: Article, p: Principal = Depends(get_principal)):
    ws = get_workspace()
    payload = await run_in_threadpool(service.article_payload, p.username, req.title, req.description, req.root_cause,
                                      [x.strip() for x in req.steps if x.strip()], req.category, req.error_message,
                                      req.environment, req.priority, req.workaround, "P")
    cid = await run_in_threadpool(service.add_reviewed_candidate, ws, "proposal", p.username, payload)
    ws.audit(p.username, p.role, "kb_proposed", f"candidate #{cid}", {"title": req.title})
    return {"candidate_id": cid, "status": "pending", "curator": ws.get_candidate(cid)["payload"]["_curator"]}


@kb.get("/proposals/mine", summary="My proposals and their review status")
async def my_proposals(p: Principal = Depends(get_principal)):
    return [c for c in get_workspace().candidates() if c["submitted_by"] == p.username]


# ---------------------------------------------------------------- admin console
admin = APIRouter(prefix="/api/v1/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9._-]+$")
    password: str = Field(min_length=8, max_length=128)
    role: Literal["engineer", "admin"]
    tier: Literal["L1", "L2", "L3"] | None = None
    full_name: str = ""
    team: str = ""


class UserUpdate(BaseModel):
    role: Literal["engineer", "admin"] | None = None
    tier: Literal["L1", "L2", "L3"] | None = None
    active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=128)


class Review(BaseModel):
    note: str | None = None
    edits: dict | None = None


class DraftPromote(BaseModel):
    draft: dict
    category: str = "Application"


@admin.get("/overview", summary="KPIs, alerts, pending work, recent activity")
async def overview():
    return await run_in_threadpool(service.admin_overview, get_workspace())


@admin.get("/users")
async def users():
    return get_workspace().list_users()


@admin.post("/users")
async def create_user(req: UserCreate, p: Principal = Depends(require_admin)):
    ws = get_workspace()
    if ws.get_user(req.username):
        raise HTTPException(409, "Username already exists")
    tier = req.tier or ("L1" if req.role == "engineer" else None)
    u = ws.create_user(req.username, req.password, req.role, req.full_name, req.team, tier)
    ws.audit(p.username, p.role, "user_created", req.username, {"role": req.role, "tier": tier})
    return u


@admin.patch("/users/{username}")
async def update_user(username: str, req: UserUpdate, p: Principal = Depends(require_admin)):
    ws = get_workspace()
    if not ws.get_user(username):
        raise HTTPException(404, "User not found")
    if username == p.username and (req.active is False or (req.role and req.role != "admin")):
        raise HTTPException(400, "You cannot deactivate or demote yourself")
    u = ws.update_user(username, req.role, req.active, req.password, req.tier)
    ws.audit(p.username, p.role, "user_updated", username, {"role": req.role, "active": req.active, "password_reset": bool(req.password)})
    return u


@admin.get("/audit")
async def audit(limit: int = Query(200, le=1000), actor: str | None = None):
    return get_workspace().audit_log(limit, actor)


@admin.get("/kb/candidates", summary="Knowledge-base approval queue")
async def candidates(status: Literal["pending", "approved", "rejected"] | None = None):
    return get_workspace().candidates(status)


@admin.post("/kb/candidates/{cid}/approve", summary="Publish to the KB and re-index in the background")
async def approve(cid: int, req: Review, p: Principal = Depends(require_admin)):
    ws = get_workspace()
    c = ws.get_candidate(cid)
    if not c or c["status"] != "pending":
        raise HTTPException(404, "No pending candidate with that id")
    try:
        out = await run_in_threadpool(service.publish_candidate, ws, p.username, cid, req.edits, req.note)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    ws.audit(p.username, p.role, "kb_approved", f"candidate #{cid}", {"incident_id": out["published_incident_id"]})
    return out


@admin.post("/kb/candidates/{cid}/reject")
async def reject(cid: int, req: Review, p: Principal = Depends(require_admin)):
    ws = get_workspace()
    c = ws.get_candidate(cid)
    if not c or c["status"] != "pending":
        raise HTTPException(404, "No pending candidate with that id")
    ws.audit(p.username, p.role, "kb_rejected", f"candidate #{cid}", {"note": req.note})
    if c.get("ticket_id"):
        ws.add_event(c["ticket_id"], p.username, "kb_rejected", f"KB proposal rejected: {req.note or 'no reason given'}")
    return ws.review_candidate(cid, p.username, "rejected", req.note)


@admin.post("/kb/articles", summary="Author and publish a knowledge article directly (admin)")
async def publish_article(req: Article, p: Principal = Depends(require_admin)):
    ws = get_workspace()
    payload = await run_in_threadpool(service.article_payload, p.username, req.title, req.description, req.root_cause,
                                      [x.strip() for x in req.steps if x.strip()], req.category, req.error_message,
                                      req.environment, req.priority, req.workaround, "A")
    cid = ws.add_candidate("admin", p.username, payload)
    out = await run_in_threadpool(service.publish_candidate, ws, p.username, cid, None, "authored by admin")
    ws.audit(p.username, p.role, "kb_published_direct", payload["incident_id"], {"title": req.title})
    return out


@admin.post("/kb/drafts/promote", summary="Turn a drafted knowledge-gap article into an approval candidate")
async def promote(req: DraftPromote, p: Principal = Depends(require_admin)):
    cid = service.candidate_from_draft(get_workspace(), p.username, req.draft, req.category)
    get_workspace().audit(p.username, p.role, "kb_draft_submitted", f"candidate #{cid}")
    return {"candidate_id": cid}


@admin.post("/reindex", summary="Rebuild indexes and hot-swap the engine (background job)")
async def reindex(force: bool = False, p: Principal = Depends(require_admin)):
    get_workspace().audit(p.username, p.role, "reindex_started", "", {"force": force})
    return service.reindex_job.start(trigger=f"manual by {p.username}", force=force)


@admin.get("/reindex")
async def reindex_status():
    return service.reindex_job.status()


@admin.post("/llm/check", summary="Live test of every model in the LLM fallback chain + one end-to-end answer")
async def llm_check(p: Principal = Depends(require_admin)):
    e = get_engine()
    chain = await run_in_threadpool(e.llm.check_chain)
    r = await run_in_threadpool(e.resolve, "Users report the application freezes when they update records", None, 5, None, None,
                                False, False, None, True)
    chain["end_to_end"] = {"question": r.query, "mode": r.llm_meta.mode, "model_used": r.llm_meta.model_used,
                           "fallback_level": r.llm_meta.fallback_level, "latency_ms": r.latency_ms.get("total"),
                           "grounded": r.validation.grounded if r.validation else None,
                           "summary": (r.resolution.summary if r.resolution else "")[:300],
                           "attempts": r.llm_meta.attempts[:6]}
    get_workspace().audit(p.username, p.role, "llm_checked", "", {"working": chain["working"]})
    return chain


@admin.get("/streaming", summary="Event streaming (Kafka / event log), consumer lag, recent alerts")
async def streaming():
    return await run_in_threadpool(service.streaming_overview)


@admin.get("/system", summary="Component health and non-secret configuration")
async def system():
    s = get_settings()
    e = get_engine()
    return {"health": e.health(), "index": e.index_meta, "reindex": service.reindex_job.status(),
            "config": {"llm_chain": s.llm_chain, "llm_gateway_url": s.llm_gateway_url, "llm_gateway_model": s.llm_gateway_model,
                       "llm_primary_model": s.llm_primary_model, "llm_fallback_models": s.fallback_models,
                       "llm_validator_model": s.llm_validator_model, "llm_mode": s.llm_mode, "llm_timeout_s": s.llm_timeout_s,
                       "embedding_model": s.embedding_model, "reranker_model": s.reranker_model, "vector_backend": s.vector_backend,
                       "ood_threshold": s.ood_threshold, "rrf_k": s.rrf_k, "rerank_k": s.rerank_k,
                       "rate_limit_per_minute": s.rate_limit_per_minute, "jwt_ttl_minutes": s.jwt_ttl_minutes,
                       "gateway_key_configured": s.gateway_configured, "openrouter_key_configured": s.openrouter_configured},
            "model_metrics": e.models.metrics if e.models.ok else {}, "roles": list(ROLES),
            "guardrails": {"layers": ["input: normalise, length, prompt-injection, secret + PII masking",
                                      "context: planted instructions in KB articles neutralised",
                                      "egress: nothing sent to the LLM (gateway / OpenRouter) carries secrets / PII",
                                      "output: masking, risky steps tagged REVIEW REQUIRED + forced escalation",
                                      "grounding: citation check, calibrated out-of-scope refusal, optional LLM judge",
                                      "access: JWT roles, rate limit, login throttle, audit log"],
                           "counters": GUARDRAIL_STATS.snapshot(), "max_query_chars": s.max_query_chars},
            "observability": {"langsmith": tracing.status(), "event_bus": get_bus().status()}}
