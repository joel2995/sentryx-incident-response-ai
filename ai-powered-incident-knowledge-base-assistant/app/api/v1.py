"""Public REST API v1."""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from app.core.guardrails import mask_sensitive, screen_input
from app.core.metrics import FEEDBACK
from app.core.security import rate_limiter, validate_query
from app.engine import get_engine
from app.observability import tracing
from app.schemas.models import (
    AgentRunRequest,
    FeedbackRequest,
    RCARequest,
    ResolveRequest,
    ResolveResponse,
    SearchRequest,
    SearchResponse,
    TriageRequest,
    TriageResponse,
)
from app.workspace.deps import get_principal, require_admin

router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_principal), Depends(rate_limiter)])


def guarded(text: str) -> str:
    """Input guardrail for endpoints without a natural "refused" answer: block injection, mask secrets/PII."""
    g = screen_input(validate_query(text))
    if g.blocked:
        raise HTTPException(400, f"Refused by input guardrail: {g.reason}")
    return g.text


@router.post("/search", response_model=SearchResponse, summary="Hybrid search over historical incidents")
async def search(req: SearchRequest):
    q = validate_query(req.query)
    return await run_in_threadpool(get_engine().search, q, req.filters, req.top_k, req.options)


@router.post("/resolve", response_model=ResolveResponse, summary="Grounded, cited resolution suggestion")
async def resolve(req: ResolveRequest):
    q = validate_query(req.query)
    e = get_engine()
    return await run_in_threadpool(e.resolve, q, req.filters, req.top_k, req.options, None, req.include_triage,
                                   req.validate_with_llm)


@router.post("/triage", response_model=TriageResponse, summary="Classify, prioritise and route a new ticket")
async def triage(req: TriageRequest):
    req.text = guarded(req.text)
    return await run_in_threadpool(get_engine().triage_svc.triage, req)


@router.post("/agents/run", summary="Multi-agent L1->L2->L3 workflow (A2A trace included)")
async def agents_run(req: AgentRunRequest):
    text = guarded(req.text)
    return await run_in_threadpool(get_engine().orchestrator.run, text, req.environment, req.l1_attempt_failed, req.filters)


@router.get("/agents/graph", summary="The agent workflow graph (LangGraph nodes, conditional edges, Mermaid source)")
async def agents_graph():
    return get_engine().orchestrator.describe()


@router.post("/rca", summary="Root-cause analysis over similar incidents")
async def rca(req: RCARequest):
    text = guarded(req.text)
    return await run_in_threadpool(get_engine().rca.analyse, text, req.filters, req.top_n)


@router.post("/feedback", summary="Submit feedback on a result or resolution")
async def feedback(req: FeedbackRequest):
    if not any([req.rating, req.fix_worked, req.correct_incident_id, req.comment]):
        raise HTTPException(422, "Provide at least one of rating, fix_worked, correct_incident_id, comment")
    e = get_engine()
    for iid in (req.incident_id, req.correct_incident_id):
        if iid and iid not in e.inc_to_rc:
            raise HTTPException(404, f"Unknown incident {iid}")
    data = req.model_dump()
    data["query"] = screen_input(req.query or "-").text  # the feedback log never stores secrets / PII either
    data["comment"] = mask_sensitive(req.comment)[0] if req.comment else None
    fid = e.feedback.add_feedback(**data)
    tracing.feedback_to_langsmith(e.feedback.trace_id_for(req.query_log_id), req.rating, req.fix_worked, data["comment"])
    FEEDBACK.labels(req.rating or req.fix_worked or "comment").inc()
    return {"feedback_id": fid, "status": "recorded"}


@router.get("/incidents/{incident_id}", summary="Full incident record")
async def incident(incident_id: str):
    df = get_engine().df
    row = df[df["incident_id"] == incident_id]
    if row.empty:
        raise HTTPException(404, "Incident not found")
    r = row.drop(columns=["document", "content_hash", "opened_ts"]).iloc[0]
    r = r.astype(object).where(r.notna(), None).to_dict()  # empty fields (NaN / NaT) -> null: NaN is not valid JSON
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v.item() if hasattr(v, "item") else v) for k, v in r.items()}


@router.get("/stats", summary="Knowledge-base and model statistics")
async def stats():
    return get_engine().kb_stats()


@router.get("/insights/emerging", summary="Emerging / major-incident detection (clusters of similar recent tickets)")
async def emerging(window_hours: int = Query(72, ge=1, le=24 * 30), min_size: int = Query(3, ge=2, le=20),
                   similarity: float = Query(0.80, ge=0.5, le=0.99)):
    return await run_in_threadpool(get_engine().emerging, window_hours, min_size, similarity)


@router.get("/insights/analytics", summary="Warehouse analytics over the real ServiceNow tickets (pipelines/analytics.py)")
async def warehouse_analytics():
    import json

    from app.core.config import get_settings

    p = get_settings().analytics_path
    if not p.exists():
        raise HTTPException(404, "No warehouse analytics yet - run: python -m pipelines.analytics")
    return json.loads(p.read_text(encoding="utf-8"))


@router.get("/feedback/summary", summary="Feedback, usage and knowledge-gap analytics (admin)", dependencies=[Depends(require_admin)])
async def feedback_summary():
    fb = get_engine().feedback
    return {"stats": fb.stats(), "recent": fb.recent_feedback(25), "knowledge_gaps": fb.knowledge_gaps(), "drafts": fb.drafts()}


@router.post("/knowledge-gaps/draft", summary="Draft a KB article for an unanswered query (admin; human review required)",
             dependencies=[Depends(require_admin)])
async def draft(query: str = Query(..., min_length=5, max_length=500)):
    return await run_in_threadpool(get_engine().draft_kb_article, query)


@router.get("/evaluation", summary="Latest evaluation results (admin)", dependencies=[Depends(require_admin)])
async def evaluation():
    import json

    from app.core.config import ROOT_DIR

    p = ROOT_DIR / "reports" / "eval_results.json"
    if not p.exists():
        raise HTTPException(404, "No evaluation results yet - run `python -m app.evaluation.run_eval`")
    return json.loads(p.read_text())
