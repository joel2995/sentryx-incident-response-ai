"""LangChain integration: expose the incident knowledge base as a LangChain Retriever and as LangChain Tools.

Why: LangChain is the common interface of the Python LLM ecosystem. Wrapping our hybrid retriever
(BM25 + bge embeddings + RRF + cross-encoder rerank) as a `BaseRetriever` means any LangChain chain or
agent can use it unchanged; the tools make search / resolve / triage callable by LangChain or LangGraph agents
(the MCP server offers the same capabilities to non-LangChain clients).

Used at runtime by the LangGraph workflow (`app/agents/graph.py`, node `retrieve_evidence`).
"""
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.tools import StructuredTool
from pydantic import ConfigDict

from app.schemas.models import SearchFilters, SearchOptions, TriageRequest


class IncidentKBRetriever(BaseRetriever):
    """Hybrid incident retriever as a LangChain retriever. Each Document = one historical incident."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    engine: Any
    top_k: int = 5
    filters: dict = {}

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        r = self.engine.search(query, SearchFilters(**self.filters), self.top_k, SearchOptions(), log_query=False)
        return [Document(
            page_content=f"{h.title}. {h.description} Root cause: {h.root_cause}. Steps: {'; '.join(h.resolution_steps)}",
            metadata={"incident_id": h.incident_id, "category": h.category, "priority": h.priority,
                      "root_cause": h.root_cause, "score": h.scores.final, "rerank": h.scores.rerank,
                      "confidence": r.confidence, "in_scope": r.in_scope})
            for h in r.results]


def langchain_tools(engine) -> list[StructuredTool]:
    """The knowledge base as LangChain tools (for LangChain / LangGraph tool-calling agents)."""

    def search_incidents(query: str, top_k: int = 5) -> list[dict]:
        """Hybrid search over historical IT incidents; returns the most similar incidents with root cause and fix."""
        docs = IncidentKBRetriever(engine=engine, top_k=top_k).invoke(query)
        return [{"incident_id": d.metadata["incident_id"], "summary": d.page_content[:300], "score": d.metadata["score"]} for d in docs]

    def resolve_incident(query: str) -> dict:
        """Grounded, cited resolution for an incident description."""
        r = engine.resolve(query, include_triage=False, log_endpoint=None)
        return {"summary": r.resolution.summary if r.resolution else None,
                "steps": [s.model_dump() for s in (r.resolution.steps if r.resolution else [])],
                "fix_accuracy": r.fix_accuracy.score if r.fix_accuracy else None, "answer_source": r.llm_meta.mode}

    def triage_ticket(text: str, environment: str = "Production") -> dict:
        """Category, ITIL priority, owning team, tier, SLA-breach risk and ETA for a ticket description."""
        return engine.triage_svc.triage(TriageRequest(text=text, environment=environment)).model_dump()

    return [StructuredTool.from_function(f) for f in (search_incidents, resolve_incident, triage_ticket)]
