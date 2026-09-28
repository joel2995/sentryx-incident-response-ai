import json

import pandas as pd
import streamlit as st

from common import ENVIRONMENTS, api, page_setup

page_setup("Multi-agent workflow (L1 → L2 → L3)", ":material/hub:")
st.markdown("An **incident-commander** orchestrates specialist agents over an **A2A** (Agent-to-Agent, JSON-RPC `tasks/send`) "
            "bus: triage → knowledge (resolve) → validator → L1 decision → RCA → L2 decision → L3 problem record.")

text = st.text_area("Incident", height=100, value="Users are reporting that the application freezes when updating records "
                    "and then throws an error saying the request didn't complete.")
c1, c2 = st.columns(2)
env = c1.selectbox("Environment", ENVIRONMENTS)
failed = c2.toggle("Simulate: L1 fix did not work", value=True, help="Forces the L1 → L2 handoff path")

if st.button("Run workflow", type="primary") and text.strip():
    with st.spinner("Agents working..."):
        st.session_state["wf"] = api("POST", "/api/v1/agents/run", json={"text": text, "environment": env, "l1_attempt_failed": failed})

wf = st.session_state.get("wf")
if not wf:
    st.stop()

st.subheader(f"Outcome: handled at **{wf['final_tier']}**")
for step in wf["timeline"]:
    st.markdown(f"- **{step['stage']}** — {step['summary']}")

tab1, tab2, tab3, tab4 = st.tabs(["Handoff packet", "Root-cause analysis", "A2A message trace", "Agent cards"])
with tab1:
    if wf["handoff_packet"]:
        st.json(wf["handoff_packet"])
        st.download_button("Download handoff packet (JSON)", json.dumps(wf["handoff_packet"], indent=2),
                           file_name=f"handoff_{wf['session_id']}.json", mime="application/json")
    else:
        st.info("Resolved at L1 - no handoff needed.")
with tab2:
    rca = wf.get("rca")
    if not rca:
        st.info("RCA runs when L1 hands off to L2.")
    else:
        st.caption(f"Method: {rca.get('method')} · {rca.get('n_similar')} similar incidents")
        for h in rca.get("hypotheses", []):
            st.markdown(f"**{h.get('root_cause')}** — confidence {float(h.get('confidence', 0)):.0%}")
            for w in h.get("why_chain", []):
                st.markdown(f"  - {w}")
            if h.get("diagnostic_checks"):
                st.markdown("  Checks: " + "; ".join(h["diagnostic_checks"]))
        if rca.get("problem_record"):
            st.markdown("**Problem record draft**")
            st.json(rca["problem_record"])
with tab3:
    tr = pd.DataFrame([{k: m[k] for k in ("seq", "from", "to", "skill", "state", "latency_ms", "task_id")} for m in wf["a2a_trace"]])
    st.dataframe(tr, hide_index=True, use_container_width=True)
    pick = st.selectbox("Inspect message", tr["seq"].tolist())
    st.json(next(m for m in wf["a2a_trace"] if m["seq"] == pick))
with tab4:
    st.json(api("GET", "/a2a/agents"))
