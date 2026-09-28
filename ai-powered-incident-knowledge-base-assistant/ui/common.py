"""Shared helpers for the Streamlit UI: API client, chart styling, small render helpers."""
import os

import plotly.graph_objects as go
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.getenv("SERVICE_API_KEY", "dev-key")

# Chart tokens (validated reference palette: single-series charts use slot 1)
SERIES_1 = "#2a78d6"
SERIES_2 = "#eb6834"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
STATUS = {"good": "#0ca30c", "warning": "#fab219", "serious": "#ec835a", "critical": "#d03b3b"}

CATEGORIES = ["Storage", "Application", "Security", "Performance", "Database", "Hardware", "Network",
              "Access Management", "Configuration", "Media Pipeline"]
PRIORITIES = ["P1", "P2", "P3", "P4"]
ENVIRONMENTS = ["Production", "Staging", "DR"]
REGIONS = ["Chennai-DC", "Bangalore-DC", "Mumbai-Cloud", "Singapore-Edge", "Frankfurt-Edge", "Virginia-Cloud"]


def api(method: str, path: str, **kw):
    try:
        r = requests.request(method, f"{API_URL}{path}", headers={"X-API-Key": API_KEY}, timeout=120, **kw)
    except requests.ConnectionError:
        st.error(f"Cannot reach the API at {API_URL}. Start it with `uvicorn app.main:app --port 8000`.")
        st.stop()
    if r.status_code >= 400:
        st.error(f"API error {r.status_code}: {r.text[:400]}")
        st.stop()
    return r.json()


def page_setup(title: str, icon: str = ":material/support_agent:"):
    st.set_page_config(page_title=f"{title} · Incident KB Assistant", page_icon=icon, layout="wide")
    st.markdown("""<style>
      .block-container {padding-top: 1.6rem; max-width: 1280px;}
      .chip {display:inline-block;padding:1px 8px;margin:0 4px 4px 0;border-radius:10px;font-size:0.78rem;
             background:#eef3fb;color:#1c5cab;border:1px solid #cde2fb}
      .muted {color:#52514e;font-size:0.85rem}
      .tag {display:inline-block;padding:1px 8px;border-radius:4px;font-size:0.75rem;font-weight:600;
            border:1px solid #d9d8d2;margin-right:4px}
    </style>""", unsafe_allow_html=True)
    st.title(title)


def chips(items) -> str:
    return " ".join(f"<span class='chip'>{i}</span>" for i in items)


def status_badge(label: str, level: str) -> str:
    icon = {"good": "✔", "warning": "▲", "serious": "◆", "critical": "✖"}[level]
    return (f"<span class='tag' style='border-color:{STATUS[level]};color:#0b0b0b'>"
            f"<span style='color:{STATUS[level]}'>{icon}</span> {label}</span>")


def bar(x, y, horizontal=False, value_fmt="{:.0f}", height=320, hover_label="Value", color=SERIES_1, x_title=None, y_title=None):
    """Single-series bar chart: thin bars, recessive grid, hover tooltip, no legend."""
    labels = [value_fmt.format(v) for v in (x if horizontal else y)]
    fig = go.Figure(go.Bar(
        x=x, y=y, orientation="h" if horizontal else "v", marker=dict(color=color, line=dict(width=0)),
        text=labels, textposition="outside", textfont=dict(color=INK_2, size=11), cliponaxis=False,
        hovertemplate=("%{y}: %{x}" if horizontal else "%{x}: %{y}") + f"<extra>{hover_label}</extra>"))
    fig.update_layout(height=height, margin=dict(l=8, r=40, t=8, b=8), bargap=0.45, showlegend=False,
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", font=dict(color=INK_2, size=12))
    grid = dict(showgrid=True, gridcolor=GRID, gridwidth=1, zeroline=False, tickfont=dict(color=MUTED))
    plain = dict(showgrid=False, tickfont=dict(color=INK_2))
    fig.update_xaxes(**(grid if horizontal else plain), title=x_title)
    fig.update_yaxes(**(plain if horizontal else grid), title=y_title, autorange="reversed" if horizontal else None)
    return fig


def line(x, y, height=280, hover_label="Incidents", y_title=None):
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines+markers", line=dict(color=SERIES_1, width=2),
                               marker=dict(size=8, color=SERIES_1, line=dict(color="#fcfcfb", width=2)),
                               hovertemplate=f"%{{x}}: %{{y}}<extra>{hover_label}</extra>"))
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=8, b=8), showlegend=False, hovermode="x unified",
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", font=dict(color=INK_2, size=12))
    fig.update_xaxes(showgrid=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(showgrid=True, gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED), title=y_title, rangemode="tozero")
    return fig


def gauge_bar(value: float, label: str):
    """Compact 0-1 meter rendered as a progress bar with the number as text (text carries meaning, not color)."""
    st.progress(min(max(value, 0.0), 1.0), text=f"{label}: **{value:.2f}**")
