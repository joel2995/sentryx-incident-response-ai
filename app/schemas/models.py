"""API contracts (Pydantic v2)."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Priority = Literal["P1", "P2", "P3", "P4"]


class IncidentRecord(BaseModel):
    """Row-level validation used by the ingestion pipeline."""
    incident_id: str
    ticket_id: str
    pattern_id: str
    root_cause_id: str
    category: str
    subcategory: str
    incident_title: str
    description: str = Field(min_length=10)
    error_message: str
    ci_name: str
    ci_type: str
    environment: str
    region: str
    impact: int = Field(ge=1, le=3)
    urgency: int = Field(ge=1, le=3)
    priority: Priority
    assignment_group: str
    support_tier: Literal["L1", "L2", "L3"]
    opened_at: datetime
    resolved_at: datetime
    resolution_time_hrs: float = Field(gt=0)
    made_sla: bool
    reopen_count: int = Field(ge=0)
    root_cause: str
    resolution_summary: str
    resolution_steps: str
    resolution_notes: str


class SearchFilters(BaseModel):
    category: list[str] | None = None
    subcategory: list[str] | None = None
    priority: list[Priority] | None = None
    environment: list[str] | None = None
    region: list[str] | None = None
    ci_type: list[str] | None = None
    support_tier: list[str] | None = None
    assignment_group: list[str] | None = None
    made_sla: bool | None = None
    opened_from: datetime | None = None
    opened_to: datetime | None = None

    def is_empty(self) -> bool:
        return all(v is None for v in self.model_dump().values())


class SearchOptions(BaseModel):
    use_bm25: bool = True
    use_dense: bool = True
    use_rerank: bool = True
    use_feedback: bool = True
    diversify: bool = True
    auto_filters: bool = Field(True, description="Extract filters from the query text (self-query)")
    expand: bool = Field(True, description="Domain query expansion for the keyword retriever")


class SearchRequest(BaseModel):
    query: str = Field(..., max_length=4000, examples=["Users say the app freezes when updating records"])
    filters: SearchFilters = SearchFilters()
    top_k: int = Field(5, ge=1, le=20)
    options: SearchOptions = SearchOptions()


class ScoreBreakdown(BaseModel):
    bm25_rank: int | None = None
    dense_rank: int | None = None
    dense_similarity: float | None = None
    rrf: float
    rerank: float | None = None
    feedback_boost: float = 0.0
    final: float
    matched_terms: list[str] = []


class IncidentHit(BaseModel):
    rank: int
    incident_id: str
    title: str
    category: str
    priority: str
    environment: str
    ci_name: str
    description: str
    root_cause: str
    resolution_summary: str
    resolution_steps: list[str]
    pattern_id: str
    root_cause_id: str
    made_sla: bool
    reopened: bool
    resolution_time_hrs: float
    scores: ScoreBreakdown


class SearchResponse(BaseModel):
    query: str
    applied_filters: dict[str, Any]
    confidence: float
    in_scope: bool
    results: list[IncidentHit]
    latency_ms: dict[str, float]
    warnings: list[str] = []


class ResolutionStep(BaseModel):
    action: str
    citations: list[str] = []


class RootCauseHypothesis(BaseModel):
    root_cause: str
    share_of_similar: float
    evidence: list[str] = []


class ValidationReport(BaseModel):
    grounded: bool
    citation_coverage: float
    invalid_citations: list[str] = []
    unsupported_claims: list[str] = []
    safety_flags: list[str] = []
    llm_verdict: str | None = None
    method: str = "rules"


class FixAssessment(BaseModel):
    score: float
    label: Literal["high", "medium", "low"]
    components: dict[str, float]


class LLMMeta(BaseModel):
    model_used: str | None = None
    fallback_level: int = 0
    mode: str = "llm"   # llm | cache | extractive
    latency_ms: float = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: list[dict[str, Any]] = []
    prompt_version: str | None = None


class ResolutionSuggestion(BaseModel):
    summary: str
    likely_root_causes: list[RootCauseHypothesis] = []
    steps: list[ResolutionStep] = []
    workaround: str | None = None
    escalate: bool = False
    escalation_reason: str | None = None
    confidence: float = 0.0


class ResolveRequest(SearchRequest):
    include_triage: bool = True
    validate_with_llm: bool = False


class ResolveResponse(BaseModel):
    query: str
    in_scope: bool
    triage: dict[str, Any] | None = None
    results: list[IncidentHit]
    resolution: ResolutionSuggestion | None
    validation: ValidationReport | None
    fix_accuracy: FixAssessment | None
    llm_meta: LLMMeta
    latency_ms: dict[str, float]
    warnings: list[str] = []
    query_log_id: int | None = None
    guardrails: dict[str, Any] | None = None
    trace_id: str | None = Field(None, description="LangSmith trace of this answer (when tracing is enabled)")


class TriageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    environment: str | None = "Production"
    ci_type: str | None = None
    region: str | None = None
    contact_type: str | None = "Self-service Portal"
    opened_at: datetime | None = None


class TriageResponse(BaseModel):
    category: str
    category_confidence: float
    category_top3: list[tuple[str, float]]
    assignment_group: str
    group_confidence: float
    impact: int
    urgency: int
    priority: Priority
    support_tier: str
    sla_target_hrs: float
    sla_breach_risk: float
    eta_hours: dict[str, float]
    escalate: bool
    escalation_reasons: list[str]
    method: str
    similar_incidents: list[str] = []


class AgentRunRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    environment: str | None = "Production"
    l1_attempt_failed: bool = Field(False, description="Simulate that the L1 fix did not work (forces handoff)")
    filters: SearchFilters = SearchFilters()


class RCARequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    filters: SearchFilters = SearchFilters()
    top_n: int = Field(20, ge=5, le=50)


class FeedbackRequest(BaseModel):
    query: str
    query_log_id: int | None = None
    incident_id: str | None = None
    rating: Literal["up", "down"] | None = None
    fix_worked: Literal["yes", "partly", "no"] | None = None
    correct_incident_id: str | None = None
    comment: str | None = Field(None, max_length=2000)
