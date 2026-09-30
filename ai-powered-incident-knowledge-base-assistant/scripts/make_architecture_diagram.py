"""Render docs/architecture.{png,jpeg,pdf}.  Usage: python scripts/make_architecture_diagram.py

Four lanes: offline data preparation (dataset -> index/models), the online query path (question -> cited answer),
the workflow/enterprise layer (agents, tickets, knowledge governance, feedback) and streaming / big data /
analytics / chatbot / observability (Kafka, SQL warehouse, Rex, LangSmith).
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs"
BG, INK, INK2, EDGE = "#fcfcfb", "#0b0b0b", "#52514e", "#b9b8b0"
FILL = {"data": "#eef3fb", "offline": "#f3f0fb", "store": "#fdf4e3", "online": "#e9f7f1", "guard": "#fdecec",
        "agent": "#fdeef3", "ext": "#f0efec", "ui": "#eef3fb"}
ACCENT = {"data": "#2a78d6", "offline": "#4a3aa7", "store": "#c98500", "online": "#1baf7a", "guard": "#d03b3b",
          "agent": "#d55181", "ext": "#898781", "ui": "#2a78d6"}
LINE_H = 2.95
DY = 36          # lanes A-C are drawn above lane D
OFF = {"y": DY}

fig, ax = plt.subplots(figsize=(20, 16.4))
ax.set_xlim(0, 200)
ax.set_ylim(0, 164)
ax.axis("off")
fig.patch.set_facecolor(BG)


def box(x, y, w, h, title, lines=(), kind="online", size=9.6, n=None):
    y += OFF["y"]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=FILL[kind], ec=ACCENT[kind], lw=1.5))
    label = f"{n}  {title}" if n else title
    ax.text(x + w / 2, y + h - 2.3, label, ha="center", va="top", fontsize=size, fontweight="bold", color=INK)
    for i, t in enumerate(lines):
        ax.text(x + w / 2, y + h - 6.0 - i * LINE_H, t, ha="center", va="top", fontsize=7.9, color=INK2)


def lane(x, y, w, h, label):
    y += OFF["y"]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.5", fc="none", ec=EDGE, lw=1, ls="--"))
    ax.text(x + 1.5, y + h - 0.9, label, ha="left", va="top", fontsize=9.5, color=INK2, fontstyle="italic", fontweight="bold")


def arrow(p, q, label=None, color=INK2, rad=0.0, ls="-", lx=0.0, ly=1.3):
    p, q = (p[0], p[1] + OFF["y"]), (q[0], q[1] + OFF["y"])
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=13, color=color, lw=1.4, ls=ls,
                                 connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((p[0] + q[0]) / 2 + lx, (p[1] + q[1]) / 2 + ly, label, ha="center", fontsize=7.4, color=INK2,
                bbox=dict(fc=BG, ec="none", pad=0.5))


ax.text(100, 162.6, "ResolveX - AI-Powered Incident Knowledge Base Assistant  -  System Architecture (dataset → user's answer)",
        ha="center", va="top", fontsize=15.5, fontweight="bold", color=INK)

# =============================================================== A. OFFLINE
lane(1, 85, 198, 36, "A.  OFFLINE  -  data engineering, knowledge-base build, indexing and model training  (scripts/, pipelines/)")
box(3, 88, 27, 27, "Source data", ["Seed incident file", "(150 rows, only 7 unique)", "ServiceNow ITSM export", "(46,606 real tickets)",
                                   "UCI incident event log", "(141k events)"], "data", n="1")
box(34, 88, 29, 27, "Data engineering (ETL)", ["itsm_etl.py: extract → profile", "clean dates, durations, labels", "8 data-quality gates",
                                               "→ SQLite warehouse", "→ calibration statistics", "(priority mix, SLA, durations)"], "offline", n="2")
box(67, 88, 30, 27, "Dataset builder", ["fix duplicated / mislabelled rows", "50 failure patterns", "101 real-world root causes",
                                        "3 writing voices per incident", "validation gates", "= 1,000-incident KB (CSV/XLSX)"], "offline", n="3")
box(101, 88, 30, 27, "Ingestion pipeline", ["Pydantic row validation", "normalise text", "mask personal data + secrets",
                                            "1 incident = 1 document", "(symptoms + error + cause + fix)", "content hash → incremental"], "offline", n="4")
box(135, 106, 29, 10.5, "Embeddings", ["bge-small-en-v1.5 (384-d)"], "offline", size=9.2, n="5a")
box(135, 96.5, 29, 8, "BM25 keyword index", ["error-code-aware tokenizer"], "offline", size=9.2, n="5b")
box(135, 87.5, 29, 7.5, "ML training", ["triage · ETA · SLA · answer selector"], "offline", size=9.2, n="5c")
box(168, 103, 29, 13, "Vector store", ["ChromaDB: documents,", "metadata + vectors (NumPy fallback)"], "store", n="6")
box(168, 88, 29, 12, "Index & model store", ["BM25 · KB snapshot", "joblib models · metrics · model card"], "store")
arrow((30, 101.5), (34, 101.5))
arrow((63, 101.5), (67, 101.5), "calibrates")
arrow((97, 101.5), (101, 101.5), "1,000 rows", ly=4.6)
arrow((131, 108), (135, 110.5))
arrow((131, 100.5), (135, 100.5))
arrow((131, 93), (135, 91.5))
arrow((164, 111), (168, 110))
arrow((164, 100.5), (168, 96))
arrow((164, 91), (168, 92))

# =============================================================== B. ONLINE
lane(1, 38, 198, 44, "B.  ONLINE  -  query path: FastAPI microservice behind a Next.js 16 web app  (question → grounded, cited answer)")
R1, H1 = 62, 16
box(3, R1, 24, H1, "Users", ["Engineers L1 / L2 / L3", "Knowledge-base admins", "MCP & REST clients"], "ui", n="7")
box(30, R1, 26, H1, "Next.js web app", ["sign-in · httpOnly session", "role-aware pages", "server-side API proxy"], "ui", n="8")
box(59, R1, 26, H1, "FastAPI + access control", ["JWT roles (RBAC) · rate limit", "login throttle · audit log", "request-id logs · /metrics"], "online", n="9")
box(88, R1, 27, H1, "Input guardrails", ["normalise · length limit", "prompt-injection refusal", "mask secrets + personal data"], "guard", n="10")
box(118, R1, 26, H1, "Query understanding", ["self-query filters", "(P1 · production · last 3 months)", "domain query expansion"], "online", n="11")
box(147, R1, 24, H1, "Hybrid retrieval", ["BM25 top-50 ∥ dense top-50", "metadata pre-filters"], "online", n="12")
box(174, R1, 23, H1, "Fusion & rerank", ["RRF (k = 60)", "cross-encoder top-20", "feedback boost · diversity"], "online", n="13")
for a, b in ((27, 30), (56, 59), (85, 88), (115, 118), (144, 147), (171, 174)):
    arrow((a, R1 + 8), (b, R1 + 8))

R2 = 41
box(174, R2, 23, 17, "Confidence gate", ["calibrated rerank + cosine", "< 0.40 → refuse", "→ propose article"], "guard", n="14")
box(146, R2, 25, 17, "Grounded resolver", ["prompt resolve-v1.4", "KB context sanitised", "every step cites INC-ids"], "online", n="15")
box(117, R2, 26, 17, "LLM gateway", ["L0 cache → L1/L2 OpenRouter", "free-model chain · breaker", "L3: ML answer selector",
                                       "egress filter (masking)"], "online", n="16")
box(88, R2, 26, 17, "Validation & output", ["citations ⊆ retrieved (≥ 80%)", "risky steps → REVIEW REQUIRED", "fix-accuracy score",
                                                     "optional LLM judge"], "guard", n="17")
box(59, R2, 26, 17, "Triage & prediction", ["TF-IDF + LR ⊕ kNN category", "ITIL impact × urgency → P1-P4", "quantile GBM ETA · SLA risk"], "online", n="18")
box(3, R2, 53, 17, "Response to the user", ["ranked similar incidents + 'why it matched' scores", "step-by-step fix, each step citing past incidents",
                                               "likely root causes · fix accuracy · validation badges", "triage (priority, team, tier, SLA, ETA) · guardrail report"],
    "ui", n="19")
arrow((185.5, R1), (185.5, R2 + 17))
arrow((174, R2 + 8.5), (171, R2 + 8.5))
arrow((146, R2 + 8.5), (143, R2 + 8.5))
arrow((117, R2 + 8.5), (114, R2 + 8.5))
arrow((88, R2 + 8.5), (85, R2 + 8.5))
arrow((59, R2 + 8.5), (56, R2 + 8.5))
arrow((182, 88), (160, R1 + H1), "indexes + models loaded at start-up (hot-swapped after re-index)", rad=0.0, lx=-12, ly=0.2)

# =============================================================== C. WORKFLOW / ENTERPRISE
lane(1, 2, 198, 33, "C.  WORKFLOW & ENTERPRISE LAYER")
box(3, 5, 46, 26, "Agent workflow (LangGraph + A2A)", ["StateGraph: retrieve_evidence → triage → resolve", "→ [validate] → L1 decide → rca → L2 decide",
                                                       "→ L3 problem record (conditional edges)", "9 agents with Agent Cards, JSON-RPC tasks/send",
                                                       "checkpointer · full message trace"], "agent", n="20")
box(52, 5, 35, 26, "Tickets & escalation", ["enter at L1 (P1 / security at L2)", "duplicate detection", "escalate one tier → least-busy engineer",
                                             "handoff packet · RCA at L2", "ITIL problem record at L3"], "agent", n="21")
box(90, 5, 38, 26, "Knowledge governance", ["engineer proposes an article", "→ curator agent: duplicate, completeness,", "   personal data, secrets, planted text",
                                             "→ admin approves / edits / rejects", "→ KB additions → hot re-index (seconds)"], "agent", n="22")
box(131, 5, 32, 26, "Continuous improvement", ["votes → ranking boost", "'did the fix work?' → fix accuracy", "knowledge gaps → AI-drafted articles",
                                               "evaluation harness · CI gate"], "agent", n="23")
box(166, 5, 31, 26, "Stores & integrations", ["workspace.db: SQLAlchemy ORM", "+ Alembic (SQLite WAL / Postgres)", "warehouse.db (ETL + stream sink)",
                                              "MCP server (6 tools)", "LangChain retriever + tools"], "store", n="24")
arrow((48, R2), (62, 31), "create ticket · escalate", ls="--", color=ACCENT["agent"], lx=11, ly=0)

# =============================================================== D. STREAMING / ANALYTICS / COPILOT / OBSERVABILITY
OFF["y"] = 0
lane(1, 2, 198, 33, "D.  KAFKA · ANALYTICS · REX CHATBOT · LANGSMITH")
box(3, 5, 40, 26, "Kafka event backbone", ["API produces domain events (keyed by ticket)", "topics: tickets · knowledge · queries ·",
                                           "feedback · guardrails · audit · alerts · logs", "Kafka broker or local event log (default)",
                                           "replay producer: real ServiceNow history"], "store", n="25")
box(47, 5, 36, 26, "Consumer groups", ["warehouse sink (idempotent)", "major-incident detector (event time)", "SLA monitor: at-risk 80% · breached",
                                       "at-least-once · committed offsets", "alerts → alerts topic → admin"], "online", n="26")
box(87, 5, 36, 26, "Warehouse analytics (SQL)", ["46,606 real tickets · fact table", "covering indexes · ANALYZE (×13)",
                                                 "CTEs · window functions", "scikit-learn long-running model",
                                                 "→ Insights page"], "offline", n="27")
box(127, 5, 35, 26, "Rex troubleshooter (chat)", ["Bayesian causes · info-gain questions", "cited steps one at a time · rule-out",
                                                "conversation stored per ticket:", "L1 → L2/L3 catch-up → admin KB article",
                                                "ML intents (92%) · LangGraph · guarded"], "agent", n="28")
box(166, 5, 31, 26, "LangSmith", ["trace per question (masked)", "retrieval · triage · LLM", "LangGraph · Rex turn spans",
                                  "feedback · experiments"], "ext", n="29")
arrow((43, 18), (47, 18))
arrow((83, 18), (87, 18))
ax.text(45, 20.5, "consume", ha="center", fontsize=7.4, color=INK2)
ax.text(85, 20.5, "sink", ha="center", fontsize=7.4, color=INK2)
arrow((62, 5 + DY), (43, 26), "domain events", ls="--", color=ACCENT["store"], lx=9, ly=0.5)
arrow((181, 38), (181, 31), None, ls="--", color=ACCENT["ext"])
ax.text(183, 34.4, "spans from every stage", fontsize=7.4, color=INK2)

ax.legend(handles=[Patch(fc=FILL[k], ec=ACCENT[k], label=lbl) for k, lbl in (
    ("data", "data source / user-facing"), ("offline", "offline processing"), ("store", "storage"), ("online", "online service"),
    ("guard", "guardrail / safety gate"), ("agent", "workflow & enterprise"), ("ext", "external service"))],
    loc="lower center", bbox_to_anchor=(0.5, -0.03), ncol=7, frameon=False, fontsize=8.5)

OUT.mkdir(exist_ok=True)
for ext in ("png", "jpeg", "pdf"):
    fig.savefig(OUT / f"architecture.{ext}", dpi=170, bbox_inches="tight", facecolor=fig.get_facecolor())
print("written:", [str(OUT / f"architecture.{e}") for e in ("png", "jpeg", "pdf")])
