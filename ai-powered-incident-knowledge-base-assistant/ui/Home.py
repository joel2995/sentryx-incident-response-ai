"""Streamlit entry point.  Run: streamlit run ui/Home.py"""
import streamlit as st

from common import API_URL, api, page_setup

page_setup("AI-Powered Incident Knowledge Base Assistant")
st.markdown("Describe an incident in plain English and get **similar past incidents**, a **grounded, cited resolution**, "
            "**triage** (category, priority, routing, SLA risk), and a multi-agent **L1 → L2 → L3** workflow.")

h = api("GET", "/ready")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Incidents indexed", f"{h['incidents']:,}")
c2.metric("Embedding model", h["embedding_model"].split("/")[-1])
c3.metric("Reranker", "on" if h["reranker"] else "off")
llm = h["llm"]
c4.metric("LLM", "OpenRouter" if llm["enabled"] else "Offline (extractive)",
          help=f"primary: {llm['primary_model']} · fallbacks: {', '.join(llm['fallback_models'])}")
if not llm["enabled"]:
    st.info("No `OPENROUTER_API_KEY` is set, so answers are **extractive**: composed from the documented historical "
            "fixes, with citations. Add a key to `.env` and restart the API to enable LLM answers.")
if llm.get("circuit_open"):
    st.warning("LLM circuit breaker is open: the provider failed repeatedly. Using the extractive fallback for now.")

st.subheader("Pages")
st.markdown("""
| Page | What it does |
|---|---|
| **Resolve** | Hybrid search + filters + grounded resolution, score explanations, feedback |
| **Triage** | Classify a new ticket: category, ITIL priority, assignment group, tier, SLA risk, ETA |
| **Agent Workflow** | Triage → L1 → L2 (RCA) → L3 (problem record) handoff with the full A2A message trace |
| **Insights** | Knowledge-base analytics and emerging / major-incident detection |
| **Evaluation** | Retrieval ablation, OOD refusal, triage and resolution-quality metrics |
| **Feedback** | Ratings, fix outcomes, knowledge gaps and AI-drafted KB articles |
""")
st.caption(f"API: {API_URL} · OpenAPI docs at {API_URL}/docs")
