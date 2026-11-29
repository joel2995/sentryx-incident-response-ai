"""Specialist agents + the L1 -> L2 -> L3 orchestration workflow.

Agents (each exposes an A2A Agent Card):
  triage-agent      classify / prioritise / route / SLA risk
  knowledge-agent   hybrid retrieval + grounded resolution
  validator-agent   groundedness, citation and safety checks + fix-accuracy score
  rca-agent         root-cause analysis (statistics + 5-Whys)
  l1-agent / l2-agent / l3-agent   support tiers that decide to resolve or hand off
The orchestrator ("incident-commander") only moves messages; every decision is logged in the trace.
"""
import uuid
from datetime import datetime, timezone

from app.agents.a2a import A2AAgent, A2ABus, AgentCard, Skill
from app.core.config import get_settings
from app.observability.tracing import traceable
from app.schemas.models import SearchFilters, TriageRequest


def _card(name, desc, skills, tier=None):
    return AgentCard(name=name, description=desc, url=f"/a2a/{name}", tier=tier,
                     skills=[Skill(id=s, name=s.replace("_", " ").title(), description=d) for s, d in skills])


class TriageAgent(A2AAgent):
    def __init__(self, triage_svc):
        super().__init__()
        self.card = _card("triage-agent", "Classifies, prioritises and routes incidents",
                          [("triage", "Category, ITIL priority, assignment group, tier, SLA risk, ETA")])
        self.handlers["triage"] = lambda d: triage_svc.triage(TriageRequest(text=d["text"], environment=d.get("environment"))).model_dump()


class KnowledgeAgent(A2AAgent):
    def __init__(self, engine):
        super().__init__()
        self.card = _card("knowledge-agent", "Searches historical incidents and drafts grounded resolutions",
                          [("search", "Hybrid search over the incident KB"), ("resolve", "Grounded, cited resolution")])
        self.engine = engine
        self.handlers["search"] = self._search
        self.handlers["resolve"] = self._resolve

    def _search(self, d):
        r = self.engine.retriever.search(d["text"], SearchFilters(**d.get("filters", {})), top_k=d.get("top_k", 5))
        return {"confidence": r.confidence, "in_scope": r.in_scope, "incident_ids": [self.engine.df.at[h.row, "incident_id"] for h in r.hits]}

    def _resolve(self, d):
        out = self.engine.resolve(d["text"], SearchFilters(**d.get("filters", {})), top_k=5, triage=d.get("triage"),
                                  validate_with_llm=False, log_endpoint="agent")
        return out.model_dump(mode="json")


class ValidatorAgent(A2AAgent):
    def __init__(self, engine):
        super().__init__()
        self.card = _card("validator-agent", "Validates AI resolutions (LLM judge + rules)",
                          [("validate", "Groundedness, citations, safety")])
        self.engine = engine
        self.handlers["validate"] = self._validate

    def _validate(self, d):
        return self.engine.validate_llm(d["text"], d["resolve_output"])


class RCAAgent(A2AAgent):
    def __init__(self, rca_svc):
        super().__init__()
        self.card = _card("rca-agent", "Root-cause analysis over similar incidents", [("rca", "Hypotheses with 5-Whys and evidence")])
        self.handlers["rca"] = lambda d: rca_svc.analyse(d["text"], SearchFilters(**d.get("filters", {})))


class CuratorAgent(A2AAgent):
    def __init__(self):
        super().__init__()
        self.card = _card("knowledge-curator", "Reviews proposed KB articles: duplicates, completeness, personal data",
                          [("review_article", "Near-duplicate search + quality checks + recommendation")])

        def review(d):
            from app.workspace.service import curate
            return curate(d["article"])
        self.handlers["review_article"] = review


class TierAgent(A2AAgent):
    """A support tier. Decision policy is explicit and explainable."""

    def __init__(self, tier: str):
        super().__init__()
        self.tier = tier
        desc = {"L1": "Service desk: applies known KB fixes", "L2": "Technical support: diagnostics and RCA",
                "L3": "Engineering / problem management: permanent fixes"}[tier]
        self.card = _card(f"{tier.lower()}-agent", desc, [("decide", f"{tier} resolve-or-handoff decision")], tier=tier)
        self.handlers["decide"] = getattr(self, f"_decide_{tier.lower()}")

    @staticmethod
    def _decide_l1(d):
        tri, res = d["triage"], d["resolve_output"]
        fa = (res.get("fix_accuracy") or {}).get("score", 0)
        reasons = []
        if d.get("l1_attempt_failed"):
            reasons.append("L1 applied the KB fix but the issue persists")
        if not res.get("in_scope"):
            reasons.append("no matching KB article")
        if fa < 0.6:
            reasons.append(f"fix accuracy {fa:.2f} < 0.60")
        if tri["priority"] in ("P1", "P2"):
            reasons.append(f"{tri['priority']} requires L2 ownership")
        if tri["support_tier"] != "L1":
            reasons.append(f"routing model assigns {tri['support_tier']}")
        if tri["category"] == "Security":
            reasons.append("security incidents go to SOC")
        return {"decision": "handoff" if reasons else "resolved", "reasons": reasons, "fix_accuracy": fa}

    @staticmethod
    def _decide_l2(d):
        rca, tri = d["rca"], d["triage"]
        hyps = rca.get("hypotheses") or []
        top_conf = float(hyps[0].get("confidence", 0)) if hyps else 0.0
        reasons = []
        if top_conf < 0.5:
            reasons.append(f"root cause uncertain (top hypothesis {top_conf:.0%})")
        if tri["priority"] == "P1":
            reasons.append("P1: engage engineering + problem management")
        if tri["support_tier"] == "L3":
            reasons.append("routing model assigns L3 (code/engineering fix required)")
        if d.get("recurrences", 0) >= 15:
            reasons.append(f"recurring root cause ({d['recurrences']} past incidents) -> problem record")
        return {"decision": "handoff" if reasons else "resolved", "reasons": reasons, "top_hypothesis_confidence": top_conf}

    @staticmethod
    def _decide_l3(d):
        rca = d["rca"]
        pr = rca.get("problem_record") or {}
        return {"decision": "problem_record_opened", "problem_record": pr,
                "change_request": {"summary": pr.get("permanent_fix", "Implement permanent fix"),
                                   "type": "normal", "requires_cab": True}}


class Orchestrator:
    def __init__(self, engine, triage_svc, rca_svc):
        self.engine = engine
        self.bus = A2ABus()
        for a in (TriageAgent(triage_svc), KnowledgeAgent(engine), ValidatorAgent(engine), RCAAgent(rca_svc), CuratorAgent(),
                  TierAgent("L1"), TierAgent("L2"), TierAgent("L3")):
            self.bus.register(a)
        self.card = _card("incident-commander", "Orchestrates triage, resolution, validation, RCA and L1-L3 handoff",
                          [("run_workflow", "End-to-end incident workflow with tiered handoff")])
        self.graph = None
        if get_settings().agent_engine == "langgraph":
            try:  # LangGraph compiles the same policy as a StateGraph; the native path below stays as the fallback
                from app.agents.graph import build_incident_graph
                self.graph = build_incident_graph(self)
            except ImportError:
                self.graph = None

    def cards(self) -> list[dict]:
        return [self.card.model_dump()] + [a.card.model_dump() for a in self.bus.agents.values()]

    @traceable("chain", "agent_workflow_L1_L3")
    def run(self, text: str, environment: str | None = "Production", l1_attempt_failed: bool = False,
            filters: SearchFilters | None = None, llm_validation: bool = True) -> dict:
        if self.graph is not None:
            from app.agents.graph import run_graph
            return run_graph(self.graph, text, environment, l1_attempt_failed,
                             (filters or SearchFilters()).model_dump(mode="json", exclude_none=True), llm_validation)
        return self._run_native(text, environment, l1_attempt_failed, filters, llm_validation)

    def describe(self) -> dict:
        if self.graph is not None:
            from app.agents.graph import graph_description
            return graph_description(self.graph)
        return {"engine": "native", "nodes": ["triage", "resolve", "validate", "l1_decide", "rca", "l2_decide", "l3_problem_record"],
                "edges": [], "mermaid": ""}

    def _run_native(self, text: str, environment: str | None, l1_attempt_failed: bool,
                    filters: SearchFilters | None, llm_validation: bool) -> dict:
        session, trace, timeline = f"sess-{uuid.uuid4().hex[:8]}", [], []
        send = lambda frm, to, skill, data: self.bus.send(trace, session, frm, to, skill, data)  # noqa: E731
        fdict = (filters or SearchFilters()).model_dump(mode="json", exclude_none=True)

        tri = send("incident-commander", "triage-agent", "triage", {"text": text, "environment": environment})
        summary = f"{tri['category']} | {tri['priority']} | {tri['assignment_group']} | tier {tri['support_tier']}"
        timeline.append({"stage": "Triage", "summary": summary})

        res = send("l1-agent", "knowledge-agent", "resolve", {"text": text, "filters": fdict, "triage": tri})
        if llm_validation and self.engine.llm.enabled and res.get("resolution"):
            v = send("l1-agent", "validator-agent", "validate", {"text": text, "resolve_output": res})
            res["validation"] = v
        l1 = send("incident-commander", "l1-agent", "decide", {"triage": tri, "resolve_output": res, "l1_attempt_failed": l1_attempt_failed})
        timeline.append({"stage": "L1", "summary": f"{l1['decision']}: " + ("; ".join(l1["reasons"]) or "KB fix applied")})
        final_tier, rca, l2, l3 = "L1", None, None, None
        packet = None

        if l1["decision"] == "handoff":
            rca = send("l2-agent", "rca-agent", "rca", {"text": text, "filters": fdict})
            top_rc = (rca.get("distribution") or [{}])[0].get("evidence", [None])[0]
            recur = 0
            if top_rc:
                rc_id = self.engine.df.loc[self.engine.df["incident_id"] == top_rc, "root_cause_id"].iat[0]
                recur = int((self.engine.df["root_cause_id"] == rc_id).sum())
            packet = self._handoff_packet(text, tri, res, l1, rca, "L1", "L2")
            l2 = send("incident-commander", "l2-agent", "decide", {"rca": rca, "triage": tri, "recurrences": recur})
            timeline.append({"stage": "L2", "summary": f"{l2['decision']}: " + ("; ".join(l2["reasons"]) or "resolved with RCA-guided diagnostics")})
            final_tier = "L2"
            if l2["decision"] == "handoff":
                packet = self._handoff_packet(text, tri, res, l2, rca, "L2", "L3")
                l3 = send("incident-commander", "l3-agent", "decide", {"rca": rca})
                timeline.append({"stage": "L3", "summary": f"problem record: {(l3.get('problem_record') or {}).get('title', 'opened')}"})
                final_tier = "L3"

        return {"session_id": session, "final_tier": final_tier, "timeline": timeline, "triage": tri,
                "resolution": res, "l1_decision": l1, "l2_decision": l2, "l3_decision": l3, "rca": rca,
                "handoff_packet": packet, "a2a_trace": trace, "evidence": [],
                "orchestrator": {"engine": "native", "path": [t["stage"] for t in timeline], "checkpoints": 0, "thread_id": session}}

    @staticmethod
    def _handoff_packet(text, tri, res, decision, rca, frm, to) -> dict:
        resol = res.get("resolution") or {}
        return {
            "handoff": f"{frm} -> {to}", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ticket_summary": text[:500],
            "triage": {k: tri[k] for k in ("category", "priority", "assignment_group", "support_tier", "impact", "urgency")},
            "sla": {"target_hrs": tri["sla_target_hrs"], "breach_risk": tri["sla_breach_risk"], "eta_hours": tri["eta_hours"]},
            "reason_for_handoff": decision["reasons"],
            "steps_already_suggested": [s["action"] for s in resol.get("steps", [])],
            "evidence_incidents": [h["incident_id"] for h in res.get("results", [])],
            "root_cause_hypotheses": [{"root_cause": h.get("root_cause"), "confidence": h.get("confidence")}
                                      for h in (rca or {}).get("hypotheses", [])],
            "next_actions": [c for h in (rca or {}).get("hypotheses", [])[:1] for c in h.get("diagnostic_checks", [])],
        }
