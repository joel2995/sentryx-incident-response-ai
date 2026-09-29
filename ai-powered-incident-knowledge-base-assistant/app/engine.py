"""Composition root: loads indexes/models once and wires services together."""
import json
import threading
import time

import numpy as np
import pandas as pd

from app.core.config import Settings, get_settings
from app.core.guardrails import mask_warning, screen_input, screen_output
from app.core.logging import get_logger
from app.feedback.store import FeedbackStore
from app.llm.openrouter_client import LLMUnavailable, OpenRouterClient, parse_json
from app.llm.prompts import KB_DRAFT_SYSTEM
from app.observability.tracing import current_trace_id, traceable
from app.retrieval.bm25 import BM25Index
from app.retrieval.embeddings import Embedder
from app.retrieval.hybrid import HybridRetriever, RetrievalResult
from app.retrieval.index import build_index, paths
from app.retrieval.reranker import Reranker
from app.retrieval.vector_store import VectorStore
from app.schemas.models import (
    FixAssessment,
    IncidentHit,
    LLMMeta,
    ResolutionSuggestion,
    ResolveResponse,
    ScoreBreakdown,
    SearchFilters,
    SearchOptions,
    SearchResponse,
    TriageRequest,
    ValidationReport,
)
from app.services.answer_selector import AnswerSelector
from app.services.ml import ModelBundle, train_all
from app.services.quality import assess_fix, root_cause_stats, validate_llm, validate_rules
from app.services.rca import RCAService, emerging_incidents
from app.services.resolution import ResolutionService, build_context
from app.services.triage import TriageService

log = get_logger(__name__)


class Engine:
    def __init__(self, s: Settings | None = None, llm_transport=None, use_reranker: bool | None = None,
                 reuse: "Engine | None" = None):
        """`reuse` = a previous engine whose loaded models/clients are kept (fast hot-reload after reindex)."""
        self.s = s or get_settings()
        t0 = time.perf_counter()
        p = paths(self.s)
        if not (p["kb"].exists() and p["emb"].exists() and p["bm25"].exists()):
            log.info("Index not found - building it now")
            build_index(self.s)
        meta = json.loads(p["meta"].read_text())
        self.embedder = reuse.embedder if reuse else Embedder([meta["embedding_model"]] if meta["embedding_kind"] != "lsa" else [], p["lsa"])
        if self.embedder.name != meta["embedding_model"]:
            # e.g. index built online with bge but the model cannot be loaded now -> rebuild with what we have
            log.warning(f"Embedding model changed ({meta['embedding_model']} -> {self.embedder.name}); rebuilding index")
            build_index(self.s, force=True)
        self.index_meta = json.loads(p["meta"].read_text())
        self.df: pd.DataFrame = pd.read_pickle(p["kb"])
        self.emb = np.load(p["emb"])
        self.bm25 = BM25Index.load(p["bm25"])
        self.store = VectorStore(self.emb, self.df["incident_id"].tolist(), self.s.vector_backend, p["chroma"])
        self.reranker = reuse.reranker if reuse else Reranker(self.s.reranker_model, self.s.use_reranker if use_reranker is None else use_reranker)
        self.feedback = reuse.feedback if reuse else FeedbackStore(self.s.database_url)
        self.retriever = HybridRetriever(self.s, self.df, self.bm25, self.embedder, self.store, self.reranker,
                                         boost_fn=self.feedback.incident_boosts)
        if not (self.s.models_dir / "triage_category.joblib").exists():
            log.info("ML models not found - training them now")
            train_all(self.df, self.s.models_dir)
        self.models = ModelBundle(self.s.models_dir)
        self.llm = reuse.llm if reuse else OpenRouterClient(self.s, transport=llm_transport)
        self.rc_stats = root_cause_stats(self.df)
        self.inc_to_rc = dict(zip(self.df["incident_id"], self.df["root_cause_id"]))
        self.selector = AnswerSelector.load(self.s.models_dir / "answer_selector.joblib")  # ML fallback (level 3)
        self.resolution = ResolutionService(self.s, self.df, self.llm, self.rc_stats, self.selector)
        self.triage_svc = TriageService(self.models, self.retriever, self.llm)
        self.rca = RCAService(self.retriever, self.llm)
        from app.agents.agents import Orchestrator  # late import: agents depend on the engine

        self.orchestrator = Orchestrator(self, self.triage_svc, self.rca)
        self.startup_s = round(time.perf_counter() - t0, 1)
        log.info(f"Engine ready in {self.startup_s}s | embeddings={self.embedder.name} | vector={self.store.backend} "
                 f"| reranker={self.reranker.available} | llm={self.llm.status()['mode']}")

    # ------------------------------------------------------------------ helpers
    def set_llm(self, client: OpenRouterClient) -> None:
        """Swap the LLM client everywhere (used by tests and for hot-reloading keys)."""
        self.llm = self.resolution.llm = self.triage_svc.llm = self.rca.llm = client

    def set_feedback_store(self, store: FeedbackStore) -> None:
        self.feedback = store
        self.retriever.boost_fn = store.incident_boosts

    def to_hits(self, rr: RetrievalResult) -> list[IncidentHit]:
        out = []
        for i, h in enumerate(rr.hits, 1):
            r = self.df.iloc[h.row]
            out.append(IncidentHit(
                rank=i, incident_id=r.incident_id, title=r.incident_title, category=r.category, priority=r.priority,
                environment=r.environment, ci_name=r.ci_name, description=r.description, root_cause=r.root_cause,
                resolution_summary=r.resolution_summary, resolution_steps=r.steps_list, pattern_id=r.pattern_id,
                root_cause_id=r.root_cause_id, made_sla=bool(r.made_sla), reopened=bool(r.reopen_count),
                resolution_time_hrs=float(r.resolution_time_hrs),
                scores=ScoreBreakdown(bm25_rank=h.bm25_rank, dense_rank=h.dense_rank,
                                      dense_similarity=None if h.dense_sim is None else round(h.dense_sim, 4),
                                      rrf=round(h.rrf, 5), rerank=None if h.rerank is None else round(h.rerank, 3),
                                      feedback_boost=round(h.boost, 3), final=round(h.final, 4), matched_terms=h.matched_terms)))
        return out

    # ------------------------------------------------------------------ use cases
    @traceable("chain", "search", process_outputs=lambda r: {"confidence": r.confidence, "in_scope": r.in_scope,
                                                           "results": [h.incident_id for h in r.results]})
    def search(self, query: str, filters: SearchFilters, top_k: int, options: SearchOptions, log_query: bool = True) -> SearchResponse:
        g = screen_input(query, self.s.max_query_chars)
        query = g.text
        if g.blocked:
            return SearchResponse(query=query, applied_filters={}, confidence=0.0, in_scope=False, results=[],
                                  latency_ms={"total": 0.0}, warnings=[g.reason])
        rr = self.retriever.search(query, filters, top_k, options)
        resp = SearchResponse(query=query, applied_filters=rr.applied_filters, confidence=rr.confidence, in_scope=rr.in_scope,
                              results=self.to_hits(rr), latency_ms=rr.latency_ms,
                              warnings=rr.warnings + ([mask_warning(g.masked)] if g.masked else []))
        if log_query:
            self.feedback.log_query("search", query, rr.applied_filters, [h.incident_id for h in resp.results],
                                    rr.confidence, rr.in_scope, latency_ms=rr.latency_ms.get("total"))
        return resp

    @traceable("chain", "resolve", process_outputs=lambda r: {
        "in_scope": r.in_scope, "results": [h.incident_id for h in r.results], "resolution": r.resolution,
        "validation": r.validation, "fix_accuracy": r.fix_accuracy, "llm_meta": r.llm_meta, "guardrails": r.guardrails})
    def resolve(self, query: str, filters: SearchFilters | None = None, top_k: int = 5, options: SearchOptions | None = None,
                triage: dict | None = None, include_triage: bool = True, validate_with_llm: bool = False,
                log_endpoint: str | None = "resolve", use_llm: bool = True) -> ResolveResponse:
        """use_llm=False gives the instant extractive answer (used where latency matters more than prose)."""
        t0 = time.perf_counter()
        g = screen_input(query, self.s.max_query_chars)  # input guardrail: everything below sees only the masked text
        query = g.text
        if g.blocked:
            return ResolveResponse(query=query, in_scope=False, results=[], validation=None, fix_accuracy=None,
                                   resolution=ResolutionSuggestion(summary=f"Refused by input guardrail: {g.reason}", escalate=False),
                                   llm_meta=LLMMeta(mode="skipped", fallback_level=0), latency_ms={"total": 0.0},
                                   warnings=[g.reason], guardrails={"input": g.as_dict()})
        rr = self.retriever.search(query, filters or SearchFilters(), top_k, options or SearchOptions())
        lat = dict(rr.latency_ms)
        if triage is None and include_triage and rr.hits:
            t = time.perf_counter()
            triage = self.triage_svc.triage(TriageRequest(text=query)).model_dump()
            lat["triage"] = round((time.perf_counter() - t) * 1000, 1)
        hits = self.to_hits(rr)
        warnings = list(rr.warnings) + ([mask_warning(g.masked)] if g.masked else [])
        out_guard = None

        if not rr.in_scope:
            sug = ResolutionSuggestion(summary="Insufficient evidence in the knowledge base - no sufficiently similar "
                                               "historical incident. Escalate to the owning team with full details.",
                                       escalate=True, escalation_reason="out of scope / low retrieval confidence", confidence=rr.confidence)
            meta, validation, fix = LLMMeta(mode="skipped", fallback_level=0), None, FixAssessment(score=0.0, label="low", components={})
        else:
            t = time.perf_counter()
            if use_llm:
                sug, meta, context = self.resolution.suggest(query, rr.hits, rr.confidence, triage)
            else:
                from app.services.resolution import root_cause_distribution
                sug = self.resolution.extractive(rr.hits, root_cause_distribution(self.df, rr.hits), rr.confidence)
                meta, context = LLMMeta(fallback_level=3, mode="extractive"), build_context(self.df, rr.hits)
            lat["generation"] = round((time.perf_counter() - t) * 1000, 1)
            out_guard = screen_output(sug)  # output guardrail: mask, tag risky steps, force escalation
            if out_guard["unsafe_steps"]:
                warnings.append("Some steps are risky and marked REVIEW REQUIRED - get L2 review / change approval first.")
            validation = validate_rules(sug, {h.incident_id for h in hits})
            if validate_with_llm and self.llm.enabled and meta.mode == "llm":
                t = time.perf_counter()
                validation = validate_llm(validation, self.llm, self.s.llm_validator_model, query, context, sug)
                lat["validation"] = round((time.perf_counter() - t) * 1000, 1)
            fix = assess_fix(rr.hits, self.df, self.rc_stats, validation, self.feedback.fix_outcomes(self.inc_to_rc))
            if meta.mode == "extractive":
                warnings.append("LLM unavailable - answer selected from documented historical fixes by the ML fallback model."
                                if self.selector.is_ml else "LLM unavailable - extractive answer from historical fixes.")
        lat["total"] = round((time.perf_counter() - t0) * 1000, 1)
        trace_id = current_trace_id()
        qid = None
        if log_endpoint:
            qid = self.feedback.log_query(log_endpoint, query, rr.applied_filters, [h.incident_id for h in hits], rr.confidence,
                                          rr.in_scope, meta.model_used, meta.fallback_level, meta.mode, meta.prompt_version, lat["total"],
                                          trace_id=trace_id)
        return ResolveResponse(query=query, in_scope=rr.in_scope, triage=triage, results=hits, resolution=sug,
                               validation=validation, fix_accuracy=fix, llm_meta=meta, latency_ms=lat, warnings=warnings,
                               query_log_id=qid, guardrails={"input": g.as_dict(), "output": out_guard}, trace_id=trace_id)

    def validate_llm(self, query: str, resolve_output: dict) -> dict:
        """Used by the validator agent: re-validate a resolve output with the LLM judge."""
        rows = self.df.index[self.df["incident_id"].isin([h["incident_id"] for h in resolve_output["results"]])]
        from app.retrieval.hybrid import Hit
        context = build_context(self.df, [Hit(int(r)) for r in rows])
        sug = ResolutionSuggestion(**resolve_output["resolution"])
        base = ValidationReport(**resolve_output["validation"]) if resolve_output.get("validation") else validate_rules(
            sug, {h["incident_id"] for h in resolve_output["results"]})
        return validate_llm(base, self.llm, self.s.llm_validator_model, query, context, sug).model_dump()

    def emerging(self, window_hours: int = 72, min_size: int = 3, sim: float = 0.80) -> dict:
        return emerging_incidents(self.df, self.emb, window_hours=window_hours, min_size=min_size, sim=sim)

    def draft_kb_article(self, query: str) -> dict:
        rr = self.retriever.search(query, top_k=3, options=SearchOptions(auto_filters=False))
        try:
            msgs = [{"role": "system", "content": KB_DRAFT_SYSTEM},
                    {"role": "user", "content": f"Unanswered question: {query}\n\nNearest (weak) matches:\n{build_context(self.df, rr.hits, 3)}"}]
            draft = parse_json(self.llm.complete(msgs, max_tokens=600).text)
            draft["generated_by"] = "llm"
        except (LLMUnavailable, ValueError):
            draft = {"title": f"DRAFT: {query[:80]}", "symptoms": [query], "possible_causes": [],
                     "diagnostic_steps": ["Collect logs and error messages", "Identify affected CI and recent changes"],
                     "open_questions": ["What is the root cause?", "Which team owns this CI?"], "generated_by": "template"}
        draft["status"] = "DRAFT - requires SME review"
        draft["id"] = self.feedback.save_draft(query, draft)
        return draft

    def kb_stats(self) -> dict:
        d = self.df
        return {"incidents": len(d), "patterns": int(d.pattern_id.nunique()), "root_causes": int(d.root_cause_id.nunique()),
                "by_category": d.category.value_counts().to_dict(), "by_priority": d.priority.value_counts().sort_index().to_dict(),
                "sla_met_by_priority": d.groupby("priority").made_sla.mean().round(3).to_dict(),
                "median_resolution_hrs_by_priority": d.groupby("priority").resolution_time_hrs.median().round(1).to_dict(),
                "top_root_causes": d.root_cause.value_counts().head(10).to_dict(),
                "by_month": d.groupby(d.opened_at.dt.to_period("M").astype(str)).size().to_dict(),
                "index": self.index_meta, "model_metrics": self.models.metrics if self.models.ok else {}}

    def health(self) -> dict:
        return {"status": "ok", "incidents": len(self.df), "embedding_model": self.embedder.name, "vector_backend": self.store.backend,
                "reranker": self.reranker.available, "llm": self.llm.status(), "models_loaded": self.models.ok,
                "startup_seconds": self.startup_s}


_engine: Engine | None = None
_lock = threading.Lock()


def reload_engine() -> Engine:
    """Build a new engine from the freshly written index (reusing loaded models) and swap it in atomically.
    Requests keep being served by the old engine until the swap."""
    global _engine
    new = Engine(reuse=_engine) if _engine is not None else Engine()
    with _lock:
        _engine = new
    return new


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                _engine = Engine()
    return _engine
