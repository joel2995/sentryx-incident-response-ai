"""LangGraph orchestration of the L1 -> L2 -> L3 incident workflow.

The workflow is a LangGraph `StateGraph`:

    START -> retrieve_evidence -> triage -> resolve -> [validate] -> l1_decide --resolved--> END
                                                                        |handoff
                                                                        v
                                                     rca -> l2_decide --resolved--> END
                                                                  |handoff
                                                                  v
                                                            l3_problem_record -> END

- LangGraph owns *control flow*: typed shared state, conditional edges for the handoff decisions, and a
  checkpointer (InMemorySaver) that snapshots the state after every node (inspectable per session/thread).
- The *work* is still done by the A2A agents: every node sends a JSON-RPC `tasks/send` message over the A2A bus
  to the responsible agent (triage-agent, knowledge-agent, validator-agent, rca-agent, l1/l2/l3-agent), so
  the A2A message trace is unchanged.
- `retrieve_evidence` uses the LangChain retriever adapter over our hybrid search.
The decisions are identical to the native orchestrator (see TierAgent), which remains the fallback.
"""
import operator
import uuid
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.integrations.langchain_adapter import IncidentKBRetriever


class IncidentState(TypedDict, total=False):
    # inputs
    session_id: str
    text: str
    environment: str
    l1_attempt_failed: bool
    filters: dict
    llm_validation: bool
    # accumulated by nodes (operator.add = append-only channels)
    trace: Annotated[list, operator.add]
    timeline: Annotated[list, operator.add]
    path: Annotated[list, operator.add]
    # outputs
    evidence: list
    triage: dict
    resolution: dict
    l1_decision: dict
    rca: dict
    recurrences: int
    l2_decision: dict
    l3_decision: dict
    handoff_packet: dict
    final_tier: str


def build_incident_graph(orch):
    """Compile the workflow graph for an Orchestrator (uses its A2A bus and engine)."""
    engine, bus = orch.engine, orch.bus

    def send(state: IncidentState, frm: str, to: str, skill: str, data: dict) -> tuple[dict, list]:
        trace: list = []
        out = bus.send(trace, state["session_id"], frm, to, skill, data)
        return out, trace

    def retrieve_evidence(state: IncidentState) -> dict:
        docs = IncidentKBRetriever(engine=engine, top_k=5, filters=state.get("filters") or {}).invoke(state["text"])
        ev = [{"incident_id": d.metadata["incident_id"], "category": d.metadata["category"],
               "root_cause": d.metadata["root_cause"], "score": round(float(d.metadata["score"]), 3)} for d in docs]
        return {"evidence": ev, "path": ["retrieve_evidence"],
                "timeline": [{"stage": "Evidence", "summary": f"{len(ev)} similar incidents via LangChain retriever"
                              + (f" (top: {ev[0]['incident_id']})" if ev else "")}]}

    def triage(state: IncidentState) -> dict:
        tri, tr = send(state, "incident-commander", "triage-agent", "triage", {"text": state["text"], "environment": state["environment"]})
        s = f"{tri['category']} | {tri['priority']} | {tri['assignment_group']} | tier {tri['support_tier']}"
        return {"triage": tri, "trace": tr, "path": ["triage"], "timeline": [{"stage": "Triage", "summary": s}]}

    def resolve(state: IncidentState) -> dict:
        res, tr = send(state, "l1-agent", "knowledge-agent", "resolve",
                       {"text": state["text"], "filters": state.get("filters") or {}, "triage": state["triage"]})
        return {"resolution": res, "trace": tr, "path": ["resolve"]}

    def validate(state: IncidentState) -> dict:
        v, tr = send(state, "l1-agent", "validator-agent", "validate", {"text": state["text"], "resolve_output": state["resolution"]})
        return {"resolution": {**state["resolution"], "validation": v}, "trace": tr, "path": ["validate"]}

    def l1_decide(state: IncidentState) -> dict:
        d, tr = send(state, "incident-commander", "l1-agent", "decide",
                     {"triage": state["triage"], "resolve_output": state["resolution"], "l1_attempt_failed": state.get("l1_attempt_failed", False)})
        return {"l1_decision": d, "trace": tr, "path": ["l1_decide"], "final_tier": "L1",
                "timeline": [{"stage": "L1", "summary": f"{d['decision']}: " + ("; ".join(d["reasons"]) or "KB fix applied")}]}

    def rca(state: IncidentState) -> dict:
        r, tr = send(state, "l2-agent", "rca-agent", "rca", {"text": state["text"], "filters": state.get("filters") or {}})
        top = (r.get("distribution") or [{}])[0].get("evidence", [None])[0]
        recur = 0
        if top:
            rc_id = engine.df.loc[engine.df["incident_id"] == top, "root_cause_id"].iat[0]
            recur = int((engine.df["root_cause_id"] == rc_id).sum())
        packet = orch._handoff_packet(state["text"], state["triage"], state["resolution"], state["l1_decision"], r, "L1", "L2")
        return {"rca": r, "recurrences": recur, "handoff_packet": packet, "trace": tr, "path": ["rca"]}

    def l2_decide(state: IncidentState) -> dict:
        d, tr = send(state, "incident-commander", "l2-agent", "decide",
                     {"rca": state["rca"], "triage": state["triage"], "recurrences": state.get("recurrences", 0)})
        s = f"{d['decision']}: " + ("; ".join(d["reasons"]) or "resolved with RCA-guided diagnostics")
        return {"l2_decision": d, "trace": tr, "path": ["l2_decide"], "final_tier": "L2", "timeline": [{"stage": "L2", "summary": s}]}

    def l3_problem_record(state: IncidentState) -> dict:
        d, tr = send(state, "incident-commander", "l3-agent", "decide", {"rca": state["rca"]})
        packet = orch._handoff_packet(state["text"], state["triage"], state["resolution"], state["l2_decision"], state["rca"], "L2", "L3")
        return {"l3_decision": d, "handoff_packet": packet, "trace": tr, "path": ["l3_problem_record"], "final_tier": "L3",
                "timeline": [{"stage": "L3", "summary": f"problem record: {(d.get('problem_record') or {}).get('title', 'opened')}"}]}

    # ---- conditional edges = the handoff policy
    def after_resolve(state: IncidentState) -> str:
        wants = state.get("llm_validation", True) and engine.llm.enabled and (state.get("resolution") or {}).get("resolution")
        return "validate" if wants else "l1_decide"

    def after_l1(state: IncidentState) -> str:
        return "handoff" if state["l1_decision"]["decision"] == "handoff" else "resolved"

    def after_l2(state: IncidentState) -> str:
        return "handoff" if state["l2_decision"]["decision"] == "handoff" else "resolved"

    g = StateGraph(IncidentState)
    for name, fn in (("retrieve_evidence", retrieve_evidence), ("triage", triage), ("resolve", resolve), ("validate", validate),
                     ("l1_decide", l1_decide), ("rca", rca), ("l2_decide", l2_decide), ("l3_problem_record", l3_problem_record)):
        g.add_node(name, fn)
    g.add_edge(START, "retrieve_evidence")
    g.add_edge("retrieve_evidence", "triage")
    g.add_edge("triage", "resolve")
    g.add_conditional_edges("resolve", after_resolve, {"validate": "validate", "l1_decide": "l1_decide"})
    g.add_edge("validate", "l1_decide")
    g.add_conditional_edges("l1_decide", after_l1, {"handoff": "rca", "resolved": END})
    g.add_edge("rca", "l2_decide")
    g.add_conditional_edges("l2_decide", after_l2, {"handoff": "l3_problem_record", "resolved": END})
    g.add_edge("l3_problem_record", END)
    return g.compile(checkpointer=InMemorySaver())


def run_graph(graph, text: str, environment: str | None, l1_attempt_failed: bool, filters: dict, llm_validation: bool) -> dict[str, Any]:
    session = f"sess-{uuid.uuid4().hex[:8]}"
    cfg = {"configurable": {"thread_id": session}}
    out = graph.invoke({"session_id": session, "text": text, "environment": environment or "Production",
                        "l1_attempt_failed": l1_attempt_failed, "filters": filters, "llm_validation": llm_validation,
                        "trace": [], "timeline": [], "path": []}, config=cfg)
    checkpoints = len(list(graph.get_state_history(cfg)))
    return {"session_id": session, "final_tier": out.get("final_tier", "L1"), "timeline": out["timeline"],
            "triage": out["triage"], "resolution": out["resolution"], "l1_decision": out.get("l1_decision"),
            "l2_decision": out.get("l2_decision"), "l3_decision": out.get("l3_decision"), "rca": out.get("rca"),
            "handoff_packet": out.get("handoff_packet"), "a2a_trace": out["trace"], "evidence": out.get("evidence", []),
            "orchestrator": {"engine": "langgraph", "path": out["path"], "checkpoints": checkpoints, "thread_id": session}}


def graph_description(graph) -> dict:
    g = graph.get_graph()
    return {"engine": "langgraph", "nodes": [n for n in g.nodes if not n.startswith("__")],
            "edges": [{"from": e.source, "to": e.target, "conditional": e.conditional, "label": e.data} for e in g.edges],
            "mermaid": g.draw_mermaid()}
