"""Render docs/architecture.{png,jpeg,pdf}.  Usage: python scripts/make_architecture_diagram.py"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs"
INK, INK2, EDGE = "#0b0b0b", "#52514e", "#b9b8b0"
FILL = {"data": "#eef3fb", "offline": "#f3f0fb", "store": "#fdf4e3", "online": "#e9f7f1", "agent": "#fdeef3",
        "ext": "#f0efec", "ui": "#eef3fb"}
ACCENT = {"data": "#2a78d6", "offline": "#4a3aa7", "store": "#c98500", "online": "#1baf7a", "agent": "#d55181",
          "ext": "#898781", "ui": "#2a78d6"}

fig, ax = plt.subplots(figsize=(18, 11))
ax.set_xlim(0, 180)
ax.set_ylim(0, 110)
ax.axis("off")
fig.patch.set_facecolor("#fcfcfb")


def box(x, y, w, h, title, lines=(), kind="online", size=10):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=FILL[kind], ec=ACCENT[kind], lw=1.4))
    ax.text(x + w / 2, y + h - 2.6, title, ha="center", va="top", fontsize=size, fontweight="bold", color=INK)
    for i, t in enumerate(lines):
        ax.text(x + w / 2, y + h - 6.6 - i * 3.3, t, ha="center", va="top", fontsize=8.2, color=INK2)
    return (x, y, w, h)


def lane(x, y, w, h, label):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.5", fc="none", ec=EDGE, lw=1, ls="--"))
    ax.text(x + 1.5, y + h - 1.2, label, ha="left", va="top", fontsize=9, color=INK2, fontstyle="italic")


def arrow(p, q, label=None, style="-|>", color=INK2, rad=0.0):
    a = FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=12, color=color, lw=1.3, connectionstyle=f"arc3,rad={rad}")
    ax.add_patch(a)
    if label:
        ax.text((p[0] + q[0]) / 2, (p[1] + q[1]) / 2 + 1.2, label, ha="center", fontsize=7.8, color=INK2,
                bbox=dict(fc="#fcfcfb", ec="none", pad=0.6))


ax.text(90, 107, "AI-Powered Incident Knowledge Base Assistant - Architecture (data → response)", ha="center", fontsize=15, fontweight="bold", color=INK)

# ---------------- offline lane
lane(2, 58, 176, 44, "OFFLINE  -  data preparation, indexing, training")
box(5, 80, 30, 18, "Source data", ["Seed xlsx (150 rows, 7 unique)", "ITSM_data.csv (46,606 real)", "UCI event log (141k events)"], "data")
box(41, 80, 32, 18, "Dataset builder", ["fix labels · 50 failure patterns", "calibrated synthetic rows", "validation gates → 1,000 rows"], "offline")
box(79, 80, 30, 18, "Ingestion pipeline", ["Pydantic row validation", "normalise · PII redaction", "document = symptoms+cause+fix"], "offline")
box(115, 86, 28, 12, "Embeddings", ["bge-small-en-v1.5 (384-d)", "fallback MiniLM → LSA"], "offline", 9.5)
box(115, 72, 28, 11, "BM25 index", ["error-code aware tokenizer"], "offline", 9.5)
box(115, 60, 28, 10, "ML training", ["triage · ETA quantiles · SLA risk"], "offline", 9.5)
box(149, 82, 27, 16, "Vector store", ["ChromaDB + metadata", "(NumPy fallback)"], "store")
box(149, 61, 27, 17, "Model & index store", ["bm25.pkl · kb.pkl", "joblib models", "metrics.json"], "store")
arrow((35, 89), (41, 89))
arrow((73, 89), (79, 89), "CSV/XLSX")
arrow((109, 92), (115, 92))
arrow((109, 86), (115, 78))
arrow((109, 84), (115, 66))
arrow((143, 92), (149, 91))
arrow((143, 77), (149, 72))
arrow((143, 65), (149, 67))

# ---------------- online lane
lane(2, 3, 176, 52, "ONLINE  -  FastAPI microservice (/api/v1, X-API-Key, rate limit, request-id logs, /metrics)")
box(5, 33, 24, 17, "Clients", ["Streamlit UI (6 pages)", "REST / OpenAPI", "A2A agents (JSON-RPC)"], "ui")
box(33, 33, 24, 17, "Guardrails", ["length · prompt injection", "PII redaction", "self-query filters"], "online")
box(61, 36, 30, 14, "Hybrid retrieval", ["BM25 top-50 ∥ dense top-50", "metadata filters"], "online")
box(61, 20, 30, 13, "Fusion & rerank", ["RRF (k=60) → cross-encoder", "+ feedback boost · diversity"], "online")
box(33, 7, 24, 20, "Confidence / OOD", ["calibrated rerank + cosine", "< 0.40 → refuse", "(no hallucinated fix)"], "online")
box(95, 36, 27, 14, "Resolver", ["grounded prompt, cites", "INC-ids, JSON output"], "online")
box(95, 20, 27, 13, "Validator + fix accuracy", ["citations · safety rules", "LLM judge (optional)"], "online")
box(95, 5, 27, 12, "Triage / ETA / RCA", ["classifier+kNN · ITIL matrix", "quantile GBM · 5-Whys"], "online")
box(128, 31, 22, 19, "LLM gateway", ["L0 cache", "L1 OpenRouter models[]", "L2 app chain · breaker", "L3 extractive answer"], "online", 9.5)
box(155, 36, 21, 14, "OpenRouter", ["gpt-4o-mini →", "gemini-flash → llama"], "ext")
box(128, 5, 48, 24, "Multi-agent workflow (A2A)", ["incident-commander → triage-agent → knowledge-agent", "→ validator-agent → L1 decide → rca-agent", "→ L2 decide → L3 problem record + change request",
                                                   "handoff packet · full message trace"], "agent")
box(61, 5, 30, 12, "Feedback store (SQLite)", ["query log · up/down votes · fix worked?", "knowledge gaps · KB drafts"], "store", 9.5)

arrow((29, 42), (33, 42), "query")
arrow((57, 43), (61, 43))
arrow((76, 36), (76, 33))
arrow((61, 25), (57, 22), rad=0.1)
arrow((91, 27), (95, 43), "top-k")
arrow((108.5, 36), (108.5, 33))
arrow((122, 43), (128, 43))
arrow((150, 43), (155, 43), "HTTPS")
arrow((95, 11), (91, 11))
arrow((12, 33), (61, 8), None, rad=0.45)
ax.text(14, 14, "feedback", fontsize=7.8, color=INK2)
arrow((76, 17), (76, 20), "boost")
arrow((122, 26), (128, 20))
arrow((160, 60.5), (82, 50), "indexes + models loaded at startup", rad=-0.05)

ax.text(90, 0.6, "Response: ranked incidents with score explanations + cited resolution + validation + fix-accuracy + triage + llm_meta (model, fallback level, latency)",
        ha="center", fontsize=9, color=INK2)
OUT.mkdir(exist_ok=True)
for ext in ("png", "jpeg", "pdf"):
    fig.savefig(OUT / f"architecture.{ext}", dpi=170, bbox_inches="tight", facecolor=fig.get_facecolor())
print("written:", [str(OUT / f"architecture.{e}") for e in ("png", "jpeg", "pdf")])
