import streamlit as st

from common import ENVIRONMENTS, REGIONS, api, chips, gauge_bar, page_setup, status_badge

page_setup("Triage a new ticket", ":material/alt_route:")
st.markdown("Predicts category and assignment group (text classifier blended with nearest-neighbour votes), derives "
            "priority from the **ITIL impact × urgency matrix**, and estimates SLA-breach risk and resolution time using "
            "only information available when the ticket is opened (no leakage).")

text = st.text_area("Ticket text", height=110,
                    value="Live broadcast stream stopped for all viewers, endless buffering on the player right now")
c1, c2, c3 = st.columns(3)
env = c1.selectbox("Environment", ENVIRONMENTS)
region = c2.selectbox("Region", REGIONS)
channel = c3.selectbox("Channel", ["Monitoring Alert", "Self-service Portal", "Phone", "Email", "Chat"])

if st.button("Triage", type="primary") and text.strip():
    t = api("POST", "/api/v1/triage", json={"text": text, "environment": env, "region": region, "contact_type": channel})
    a, b, c, d = st.columns(4)
    a.metric("Category", t["category"], f"{t['category_confidence']:.0%} confidence", delta_color="off")
    b.metric("Priority", t["priority"], f"impact {t['impact']} · urgency {t['urgency']}", delta_color="off")
    c.metric("Route to", t["support_tier"], t["assignment_group"], delta_color="off")
    d.metric("ETA (p50 / p90)", f"{t['eta_hours']['p50']} h", f"p90 {t['eta_hours']['p90']} h · SLA {t['sla_target_hrs']:.0f} h", delta_color="off")
    gauge_bar(t["sla_breach_risk"], "SLA-breach risk")
    if t["escalate"]:
        st.markdown(status_badge("Escalate", "serious") + " " + ", ".join(t["escalation_reasons"]), unsafe_allow_html=True)
    else:
        st.markdown(status_badge("Standard handling", "good"), unsafe_allow_html=True)
    st.markdown("**Category candidates:** " + ", ".join(f"{k} ({v:.0%})" for k, v in t["category_top3"]))
    st.markdown("**Nearest historical incidents:** " + chips(t["similar_incidents"]), unsafe_allow_html=True)
    st.caption(f"Method: {t['method']}")
