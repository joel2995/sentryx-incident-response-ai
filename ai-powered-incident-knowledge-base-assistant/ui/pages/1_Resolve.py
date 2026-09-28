import streamlit as st

from common import CATEGORIES, ENVIRONMENTS, PRIORITIES, REGIONS, api, chips, gauge_bar, page_setup, status_badge

page_setup("Resolve an incident", ":material/search:")

SAMPLES = {
    "Slow this morning": "The system seems to be struggling to keep up with requests this morning. Even basic actions are taking a long time to respond. What could be going wrong and how can we fix it?",
    "Records freeze": "Users are reporting that the application sometimes freezes when trying to open or update records. After a while it throws an error saying the request didn't complete. What steps should we take to resolve this?",
    "Remote access denied": "Some team members are unable to access the company network remotely today even though their login credentials are correct. They are getting denied when trying to connect from home. What should we check?",
    "Slows after restart": "Our application runs fine after a restart but after some time it starts slowing down and eventually becomes unresponsive. Restarting fixes it temporarily. What might be causing this behavior?",
}

with st.sidebar:
    st.header("Filters")
    f_cat = st.multiselect("Category", CATEGORIES)
    f_pri = st.multiselect("Priority", PRIORITIES)
    f_env = st.multiselect("Environment", ENVIRONMENTS)
    f_reg = st.multiselect("Region", REGIONS)
    f_sla = st.selectbox("SLA outcome", ["Any", "Met", "Missed"])
    st.header("Options")
    top_k = st.slider("Results", 3, 10, 5)
    use_rerank = st.toggle("Cross-encoder rerank", True)
    auto_filters = st.toggle("Extract filters from query text", True, help="e.g. 'P1 database issues in production last month'")
    use_feedback = st.toggle("Feedback-boosted ranking", True)
    validate_llm = st.toggle("LLM validation (judge)", False, help="Needs an OpenRouter key; adds one LLM call")

st.caption("Try a sample question from the project brief:")
cols = st.columns(len(SAMPLES))
for c, (label, text) in zip(cols, SAMPLES.items()):
    if c.button(label, use_container_width=True):
        st.session_state["query"] = text

query = st.text_area("Describe the incident", key="query", height=100,
                     placeholder="e.g. Checkout API returns 502 errors intermittently since the release")
go = st.button("Find resolution", type="primary")

if go and query.strip():
    filters = {k: v for k, v in {"category": f_cat, "priority": f_pri, "environment": f_env, "region": f_reg}.items() if v}
    if f_sla != "Any":
        filters["made_sla"] = f_sla == "Met"
    payload = {"query": query, "filters": filters, "top_k": top_k, "validate_with_llm": validate_llm,
               "options": {"use_rerank": use_rerank, "auto_filters": auto_filters, "use_feedback": use_feedback}}
    with st.spinner("Searching the knowledge base and drafting a resolution..."):
        st.session_state["resp"] = api("POST", "/api/v1/resolve", json=payload)
        st.session_state["fb_sent"] = set()

r = st.session_state.get("resp")
if not r:
    st.stop()

for w in r["warnings"]:
    st.warning(w)

res, meta, val, fix, tri = r["resolution"], r["llm_meta"], r["validation"], r["fix_accuracy"], r["triage"]
left, right = st.columns([3, 2], gap="large")
with left:
    st.subheader("Suggested resolution")
    st.markdown(res["summary"])
    if res["steps"]:
        for i, s in enumerate(res["steps"], 1):
            st.markdown(f"**{i}.** {s['action']}  " + chips(s["citations"]), unsafe_allow_html=True)
    if res.get("workaround"):
        st.markdown(f"**Workaround:** {res['workaround']}")
    if res["likely_root_causes"]:
        st.markdown("**Likely root causes** (share of similar incidents)")
        for h in res["likely_root_causes"]:
            st.progress(h["share_of_similar"], text=f"{h['share_of_similar']:.0%} · {h['root_cause']}")
    if res["escalate"]:
        st.markdown(status_badge(f"Escalate: {res.get('escalation_reason') or 'recommended'}", "serious"), unsafe_allow_html=True)

with right:
    st.subheader("Assessment")
    if fix:
        gauge_bar(fix["score"], f"Fix accuracy ({fix['label']})")
        with st.expander("Fix-accuracy components"):
            st.json(fix["components"])
    gauge_bar(res["confidence"], "Answer confidence")
    if val:
        badges = [status_badge("Grounded" if val["grounded"] else "Not grounded", "good" if val["grounded"] else "critical"),
                  status_badge(f"Citations {val['citation_coverage']:.0%}", "good" if val["citation_coverage"] >= 0.8 else "warning")]
        badges += [status_badge(f, "critical") for f in val["safety_flags"]]
        if val.get("llm_verdict"):
            badges.append(status_badge(f"LLM judge: {val['llm_verdict']}", "good" if val["llm_verdict"] == "pass" else "critical"))
        st.markdown(" ".join(badges), unsafe_allow_html=True)
    mode = {"llm": f"LLM · {meta['model_used']} · fallback level {meta['fallback_level']}",
            "cache": f"cache · {meta['model_used']}", "extractive": "Extractive fallback (no LLM)", "skipped": "Not generated (out of scope)"}[meta["mode"]]
    st.markdown(f"<div class='muted'>Answer source: {mode}<br>Latency: {r['latency_ms']['total']:.0f} ms · "
                f"prompt {meta.get('prompt_version') or '-'}</div>", unsafe_allow_html=True)
    if tri:
        st.markdown("**Triage**")
        st.markdown(f"{tri['category']} · **{tri['priority']}** · {tri['assignment_group']} · tier {tri['support_tier']}  \n"
                    f"SLA {tri['sla_target_hrs']:.0f} h · breach risk {tri['sla_breach_risk']:.0%} · ETA p50 {tri['eta_hours']['p50']} h / p90 {tri['eta_hours']['p90']} h")

st.divider()
st.subheader(f"Similar historical incidents ({len(r['results'])})")
sent = st.session_state.setdefault("fb_sent", set())
for h in r["results"]:
    sc = h["scores"]
    title = f"#{h['rank']} {h['incident_id']} · {h['title']} · {h['category']} · {h['priority']} · score {sc['final']:.2f}"
    with st.expander(title, expanded=h["rank"] == 1):
        a, b = st.columns([3, 2])
        with a:
            st.markdown(f"**Symptoms:** {h['description']}")
            st.markdown(f"**Root cause:** {h['root_cause']}")
            st.markdown("**Resolution steps:**\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(h["resolution_steps"], 1)))
            outcome = status_badge("SLA met" if h["made_sla"] else "SLA missed", "good" if h["made_sla"] else "warning")
            outcome += status_badge("Reopened", "serious") if h["reopened"] else ""
            st.markdown(outcome + f" <span class='muted'>resolved in {h['resolution_time_hrs']:.1f} h · CI {h['ci_name']} · {h['environment']}</span>",
                        unsafe_allow_html=True)
        with b:
            st.markdown("**Why it matched**")
            st.markdown(f"<div class='muted'>BM25 rank {sc['bm25_rank'] or '–'} · dense rank {sc['dense_rank'] or '–'} "
                        f"(cos {sc['dense_similarity'] or 0:.2f})<br>RRF {sc['rrf']:.4f} · rerank {sc['rerank'] if sc['rerank'] is not None else '–'}"
                        f" · feedback boost {sc['feedback_boost']:+.2f}</div>", unsafe_allow_html=True)
            if sc["matched_terms"]:
                st.markdown(chips(sc["matched_terms"]), unsafe_allow_html=True)
            key = h["incident_id"]
            c1, c2, c3 = st.columns(3)
            for col, label, body in ((c1, "👍 Helpful", {"rating": "up"}), (c2, "👎 Not relevant", {"rating": "down"}),
                                     (c3, "✅ Correct one", {"correct_incident_id": key})):
                if col.button(label, key=f"{label}-{key}", disabled=(key, label) in sent):
                    api("POST", "/api/v1/feedback", json={"query": r["query"], "query_log_id": r["query_log_id"],
                                                          "incident_id": key, **body})
                    sent.add((key, label))
                    st.toast("Feedback recorded - it will influence future rankings.")

st.divider()
with st.form("outcome"):
    st.markdown("**Did the suggested fix work?**")
    worked = st.radio("Outcome", ["yes", "partly", "no"], horizontal=True, label_visibility="collapsed")
    comment = st.text_input("Comment (optional)")
    if st.form_submit_button("Submit outcome") and r["results"]:
        api("POST", "/api/v1/feedback", json={"query": r["query"], "query_log_id": r["query_log_id"],
                                              "incident_id": r["results"][0]["incident_id"], "fix_worked": worked,
                                              "comment": comment or None})
        st.success("Thanks - fix outcomes update the fix-accuracy score for this root cause.")
