import pandas as pd
import streamlit as st

from common import api, page_setup

page_setup("Feedback & continuous improvement", ":material/forum:")
st.markdown("Feedback closes the loop: 👍/👎 and *correct incident* votes boost or demote incidents in ranking; "
            "*did the fix work?* outcomes adjust the fix-accuracy score of that root cause; low-confidence and "
            "down-voted queries surface as **knowledge gaps** that can be drafted into new KB articles.")

d = api("GET", "/api/v1/feedback/summary")
q, f = d["stats"]["queries"], d["stats"]["feedback"]
a, b, c, e = st.columns(4)
a.metric("Queries logged", q["n"] or 0)
b.metric("Avg confidence", f"{(q['conf'] or 0):.2f}")
c.metric("Feedback events", f["n"] or 0, f"👍 {f['up'] or 0} · 👎 {f['down'] or 0}", delta_color="off")
e.metric("Fix worked", f"{f['fy'] or 0} yes", f"{f['fp'] or 0} partly · {f['fn'] or 0} no", delta_color="off")

if d["stats"]["llm_usage"]:
    st.markdown("**Answer sources (resolve)**")
    st.dataframe(pd.DataFrame(d["stats"]["llm_usage"]), hide_index=True, use_container_width=True)

st.subheader("Knowledge gaps")
gaps = pd.DataFrame(d["knowledge_gaps"])
if gaps.empty:
    st.info("No gaps yet: queries with confidence < 0.5 or negative feedback appear here.")
else:
    st.dataframe(gaps, hide_index=True, use_container_width=True)
    pick = st.selectbox("Draft a KB article for", gaps["query"].tolist())
    if st.button("Draft article (human review required)"):
        st.json(api("POST", "/api/v1/knowledge-gaps/draft", params={"query": pick}))

if d["drafts"]:
    st.subheader("Drafted articles (pending review)")
    for dr in d["drafts"]:
        with st.expander(f"#{dr['id']} {dr['draft'].get('title', '')} · {dr['status']}"):
            st.json(dr["draft"])

st.subheader("Recent feedback")
st.dataframe(pd.DataFrame(d["recent"]), hide_index=True, use_container_width=True)
