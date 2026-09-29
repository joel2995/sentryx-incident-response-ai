"""Hybrid retrieval: BM25 || dense -> Reciprocal Rank Fusion -> cross-encoder rerank -> feedback boost -> diversify."""
import time
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.metrics import STAGE_LATENCY
from app.core.security import detect_prompt_injection
from app.observability.tracing import traceable
from app.retrieval.bm25 import BM25Index
from app.retrieval.embeddings import Embedder
from app.retrieval.expansion import expand_query
from app.retrieval.filters import extract_filters, filter_mask, merge_filters
from app.retrieval.reranker import Reranker, calibrated, sigmoid
from app.retrieval.vector_store import VectorStore
from app.schemas.models import SearchFilters, SearchOptions


@dataclass
class Hit:
    row: int
    bm25_rank: int | None = None
    dense_rank: int | None = None
    dense_sim: float | None = None
    rrf: float = 0.0
    rerank: float | None = None
    boost: float = 0.0
    final: float = 0.0
    matched_terms: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    query: str
    hits: list[Hit]
    confidence: float
    in_scope: bool
    applied_filters: dict
    latency_ms: dict
    warnings: list[str]


class HybridRetriever:
    def __init__(self, s: Settings, df: pd.DataFrame, bm25: BM25Index, embedder: Embedder,
                 store: VectorStore, reranker: Reranker, boost_fn=None):
        self.s, self.df, self.bm25, self.embedder, self.store, self.reranker = s, df, bm25, embedder, store, reranker
        self.boost_fn = boost_fn or (lambda: {})
        # "last month" etc. are resolved against the historical incident record, not against articles
        # published today (learned incidents carry today's date and would otherwise shift the clock)
        hist = df[df["source"] != "ticket_learned"] if "source" in df else df
        self.data_clock = (hist if len(hist) else df)["opened_at"].max()
        self.all_rows = np.arange(len(df))

    @traceable("retriever", "hybrid_retrieval", process_outputs=lambda r: {
        "confidence": r.confidence, "in_scope": r.in_scope, "applied_filters": r.applied_filters, "latency_ms": r.latency_ms,
        "warnings": r.warnings, "hits": [{"row": h.row, "bm25_rank": h.bm25_rank, "dense_rank": h.dense_rank,
                                          "rerank": h.rerank, "final": h.final} for h in r.hits]})
    def search(self, query: str, filters: SearchFilters | None = None, top_k: int = 5,
               options: SearchOptions | None = None) -> RetrievalResult:
        opt = options or SearchOptions()
        filters = filters or SearchFilters()
        lat, warnings = {}, []
        t = time.perf_counter()

        if detect_prompt_injection(query):
            return RetrievalResult(query, [], 0.0, False, {}, {"total": 0.0},
                                   ["Query looks like a prompt-injection attempt; refused."])

        if opt.auto_filters:
            auto, notes = extract_filters(query, self.data_clock)
            filters = merge_filters(filters, auto)
            warnings += notes
        mask = filter_mask(self.df, filters)
        candidates = self.all_rows[mask]
        applied = {k: v for k, v in filters.model_dump(mode="json").items() if v is not None}
        if len(candidates) == 0:
            return RetrievalResult(query, [], 0.0, False, applied, {"total": _ms(t)}, warnings + ["No incidents match the filters."])

        hits: dict[int, Hit] = {}
        k = self.s.candidate_k
        if opt.use_bm25:
            t1 = time.perf_counter()
            kw_query = query
            if opt.expand:
                kw_query, added = expand_query(query)
                if added:
                    lat["expanded_terms"] = len(added)
            for rank, (row, _) in enumerate(self.bm25.search(kw_query, candidates, k), 1):
                hits.setdefault(row, Hit(row)).bm25_rank = rank
            lat["bm25"] = _ms(t1)
        if opt.use_dense:
            t1 = time.perf_counter()
            qv = self.embedder.encode_query(query)
            for rank, (row, sim) in enumerate(self.store.search(qv, candidates, k, filters), 1):
                h = hits.setdefault(row, Hit(row))
                h.dense_rank, h.dense_sim = rank, sim
            lat["dense"] = _ms(t1)
            if len(hits):  # fill dense sims for BM25-only hits (used for confidence / explanation)
                missing = [h for h in hits.values() if h.dense_sim is None]
                if missing:
                    sims = self.store.emb[[h.row for h in missing]] @ qv
                    for h, sv in zip(missing, sims):
                        h.dense_sim = float(sv)

        for h in hits.values():  # Reciprocal Rank Fusion
            h.rrf = sum(1.0 / (self.s.rrf_k + r) for r in (h.bm25_rank, h.dense_rank) if r)
        ranked = sorted(hits.values(), key=lambda h: -h.rrf)

        reranked = False
        if opt.use_rerank and self.reranker.available and ranked:
            t1 = time.perf_counter()
            pool = ranked[: self.s.rerank_k]
            scores = self.reranker.score(query, [self.df.at[h.row, "document"] for h in pool])
            for h, sc in zip(pool, scores):
                h.rerank = sc
            ranked = sorted(pool, key=lambda h: -h.rerank) + ranked[self.s.rerank_k:]
            reranked = True
            lat["rerank"] = _ms(t1)
        elif opt.use_rerank and not self.reranker.available:
            warnings.append("Reranker unavailable - using fused ranking.")

        max_rrf = 2.0 / (self.s.rrf_k + 1)
        boosts = self.boost_fn() if opt.use_feedback else {}
        for h in ranked:
            # display/ranking score: logit/2 keeps separation among strong matches; OOD gating uses calibrated()
            base = sigmoid(h.rerank / 2) if h.rerank is not None else h.rrf / max_rrf
            h.boost = boosts.get(self.df.at[h.row, "incident_id"], 0.0) * self.s.feedback_boost_weight
            h.final = base + h.boost
        if boosts:
            head = sorted(ranked[: self.s.rerank_k], key=lambda h: -h.final)
            ranked = head + ranked[self.s.rerank_k:]

        final = self._diversify(ranked, top_k) if opt.diversify else ranked[:top_k]
        for h in final:
            h.matched_terms = self.bm25.matched_terms(query, h.row)[:12]

        confidence = self._confidence(final, reranked)
        in_scope = confidence >= self.s.ood_threshold
        if not in_scope:
            warnings.append("Low confidence: no sufficiently similar historical incident found.")
        lat["total"] = _ms(t)
        STAGE_LATENCY.labels("retrieval").observe(lat["total"] / 1000)
        return RetrievalResult(query, final, confidence, in_scope, applied, lat, warnings)

    def _diversify(self, ranked: list[Hit], top_k: int, per_cause: int = 2) -> list[Hit]:
        """Cap results per root cause so the engineer sees alternative fixes, not 5 copies of one."""
        out, seen, spill = [], Counter(), []
        for h in ranked:
            rc = self.df.at[h.row, "root_cause_id"]
            if seen[rc] < per_cause:
                out.append(h)
                seen[rc] += 1
            else:
                spill.append(h)
            if len(out) == top_k:
                return out
        return (out + spill)[:top_k]

    @staticmethod
    def _confidence(hits: list[Hit], reranked: bool) -> float:
        """Blend of calibrated cross-encoder relevance and dense similarity of the top hit.
        Dense cosine (bge-small): unrelated questions ~0.45-0.53, incident questions >= 0.62."""
        if not hits:
            return 0.0
        top = hits[0]
        dense = float(np.clip(((top.dense_sim or 0.0) - 0.50) / 0.25, 0, 1))
        if reranked and top.rerank is not None:
            return round(0.5 * calibrated(top.rerank) + 0.5 * dense, 3)
        return round(dense, 3)

    def neighbours(self, row_vec: np.ndarray, rows: np.ndarray, k: int) -> list[tuple[int, float]]:
        sims = self.store.emb[rows] @ row_vec
        order = np.argsort(-sims)[:k]
        return [(int(rows[i]), float(sims[i])) for i in order]


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)
