"""LangGraph orchestration and the LangChain adapter (runs on the shared engine; LLM offline)."""
import pytest

pytest.importorskip("langgraph")

DB = "Users are reporting that the application freezes when updating records and then throws an error saying the request didn't complete."
LOCKOUT = "I keep getting locked out of my account even after it is unlocked"


def test_graph_is_the_active_orchestrator(engine):
    assert engine.orchestrator.graph is not None
    d = engine.orchestrator.describe()
    assert d["engine"] == "langgraph" and {"retrieve_evidence", "triage", "resolve", "l1_decide", "rca", "l2_decide", "l3_problem_record"} <= set(d["nodes"])
    conditional = {(x["from"], x["to"]) for x in d["edges"] if x["conditional"]}
    assert {("l1_decide", "rca"), ("l1_decide", "__end__"), ("l2_decide", "l3_problem_record")} <= conditional
    assert "graph TD" in d["mermaid"]


@pytest.mark.parametrize("failed", [True, False])
def test_graph_matches_native_decisions(engine, failed):
    g = engine.orchestrator.run(DB, "Production", l1_attempt_failed=failed)
    n = engine.orchestrator._run_native(DB, "Production", failed, None, True)
    assert (g["final_tier"], g["l1_decision"]["decision"]) == (n["final_tier"], n["l1_decision"]["decision"])
    assert g["orchestrator"]["engine"] == "langgraph" and g["orchestrator"]["checkpoints"] >= len(g["orchestrator"]["path"])
    assert [m["skill"] for m in g["a2a_trace"]][:2] == ["triage", "resolve"]            # work still flows over A2A
    assert g["evidence"] and g["evidence"][0]["incident_id"].startswith("INC-")        # LangChain retriever node


def test_graph_ends_at_l1_when_the_kb_fix_suffices(engine):
    g = engine.orchestrator.run(LOCKOUT, "Production", l1_attempt_failed=False)
    assert g["final_tier"] == "L1" and g["l1_decision"]["decision"] == "resolved"
    assert "rca" not in g["orchestrator"]["path"] and g["handoff_packet"] is None     # conditional edge -> END


def test_langchain_retriever_and_tools(engine):
    from app.integrations.langchain_adapter import IncidentKBRetriever, langchain_tools
    docs = IncidentKBRetriever(engine=engine, top_k=3).invoke("x509 certificate has expired")
    assert len(docs) == 3 and docs[0].metadata["incident_id"].startswith("INC-") and "Certificate" in docs[0].page_content
    tools = {t.name: t for t in langchain_tools(engine)}
    assert set(tools) == {"search_incidents", "resolve_incident", "triage_ticket"}
    assert tools["triage_ticket"].invoke({"text": "DNS names are not resolving for internal services"})["category"] == "Network"
    assert tools["search_incidents"].invoke({"query": "vpn denied from home", "top_k": 2})[0]["incident_id"].startswith("INC-")
