import pandas as pd
import streamlit as st

from common import api, bar, line, page_setup, status_badge

page_setup("Knowledge-base insights", ":material/insights:")
s = api("GET", "/api/v1/stats")

a, b, c, d = st.columns(4)
a.metric("Incidents", f"{s['incidents']:,}")
b.metric("Failure patterns", s["patterns"])
c.metric("Distinct root causes", s["root_causes"])
tot = sum(s["by_priority"].values())
d.metric("SLA met overall", f"{sum(s['sla_met_by_priority'][p] * n for p, n in s['by_priority'].items()) / tot:.0%}")

l, r = st.columns(2, gap="large")
with l:
    st.markdown("**Incidents by category**")
    cat = pd.Series(s["by_category"]).sort_values(ascending=False)
    st.plotly_chart(bar(cat.values.tolist(), cat.index.tolist(), horizontal=True, hover_label="Incidents"), use_container_width=True)
with r:
    st.markdown("**SLA met by priority**")
    sla = pd.Series(s["sla_met_by_priority"]).sort_index()
    st.plotly_chart(bar(sla.index.tolist(), (sla * 100).round(1).tolist(), value_fmt="{:.0f}%", hover_label="SLA met %",
                        y_title="% met"), use_container_width=True)
    st.caption("P1/P2 miss SLA most often, the same pattern seen in the real ServiceNow event log used for calibration.")

st.markdown("**Monthly incident volume**")
m = pd.Series(s["by_month"])
st.plotly_chart(line(m.index.tolist(), m.values.tolist()), use_container_width=True)

l, r = st.columns(2, gap="large")
with l:
    st.markdown("**Median resolution time (hours) by priority**")
    med = pd.Series(s["median_resolution_hrs_by_priority"]).sort_index()
    st.plotly_chart(bar(med.index.tolist(), med.values.tolist(), value_fmt="{:.1f} h", hover_label="Median hours", height=260),
                    use_container_width=True)
with r:
    st.markdown("**Most frequent root causes**")
    st.dataframe(pd.DataFrame({"root cause": list(s["top_root_causes"]), "incidents": list(s["top_root_causes"].values())}),
                 hide_index=True, use_container_width=True, height=260)

st.divider()
st.subheader("Emerging / major-incident detection")
st.markdown("Clusters of near-identical incidents in a recent window, compared with the pattern's baseline rate. "
            "The window is anchored to the knowledge base's latest incident.")
c1, c2, c3 = st.columns(3)
win = c1.slider("Window (hours)", 24, 24 * 30, 24 * 14, step=24)
size = c2.slider("Min cluster size", 2, 8, 3)
sim = c3.slider("Similarity", 0.70, 0.95, 0.80, 0.01)
e = api("GET", "/api/v1/insights/emerging", params={"window_hours": win, "min_size": size, "similarity": sim})
st.caption(f"{e['incidents_in_window']} incidents between {e['window_start'][:16]} and {e['window_end'][:16]}")
if not e["clusters"]:
    st.info("No clusters in this window.")
for cl in e["clusters"]:
    badge = status_badge("Possible major incident", "critical") if cl["major_incident_suspected"] else status_badge("Cluster", "warning")
    st.markdown(f"{badge} **{cl['title']}** ({cl['pattern_id']}) · {cl['count']} tickets vs {cl['expected_in_window']} expected "
                f"(×{cl['spike_ratio']}) · CIs {', '.join(cl['cis'])} · regions {', '.join(cl['regions'])}", unsafe_allow_html=True)
