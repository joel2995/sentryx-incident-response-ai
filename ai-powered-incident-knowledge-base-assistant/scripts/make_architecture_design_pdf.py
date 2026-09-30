# ruff: noqa: E501  (long lines are prose shown in the PDF)
"""Build Architecture_and_Design.pdf - capstone deliverables 1 (architecture diagram) and 2 (design decisions and trade-offs).

Usage: python scripts/make_architecture_diagram.py && python scripts/make_architecture_design_pdf.py
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Architecture_and_Design.pdf"
DIAGRAM = ROOT / "docs" / "architecture.png"

FONT_DIR = Path("C:/Windows/Fonts")
try:
    pdfmetrics.registerFont(TTFont("Body", str(FONT_DIR / "segoeui.ttf")))
    pdfmetrics.registerFont(TTFont("Body-Bold", str(FONT_DIR / "segoeuib.ttf")))
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body", boldItalic="Body-Bold")
    BODY, BOLD = "Body", "Body-Bold"
except Exception:  # non-Windows fallback
    BODY, BOLD = "Helvetica", "Helvetica-Bold"

INK, INK2, MUTED = colors.HexColor("#1b1b1a"), colors.HexColor("#52514e"), colors.HexColor("#898781")
ACCENT, ACCENT_SOFT, LINE = colors.HexColor("#2a78d6"), colors.HexColor("#eef3fb"), colors.HexColor("#d9d8d2")

S = {
    "title": ParagraphStyle("title", fontName=BOLD, fontSize=25, leading=31, textColor=INK, alignment=TA_CENTER, spaceAfter=8),
    "subtitle": ParagraphStyle("subtitle", fontName=BODY, fontSize=12.5, leading=18, textColor=INK2, alignment=TA_CENTER),
    "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=18, leading=23, textColor=ACCENT, spaceBefore=2, spaceAfter=7),
    "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=12.5, leading=17, textColor=INK, spaceBefore=10, spaceAfter=4),
    "body": ParagraphStyle("body", fontName=BODY, fontSize=9.6, leading=13.8, textColor=INK, spaceAfter=4),
    "small": ParagraphStyle("small", fontName=BODY, fontSize=8.4, leading=11.5, textColor=INK2),
    "cell": ParagraphStyle("cell", fontName=BODY, fontSize=8.4, leading=11.3, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName=BOLD, fontSize=8.4, leading=11.3, textColor=INK),
    "bullet": ParagraphStyle("bullet", fontName=BODY, fontSize=9.6, leading=13.8, textColor=INK, leftIndent=13, bulletIndent=3, spaceAfter=1),
}
story: list = []


def P(text, style="body"):
    story.append(Paragraph(text, S[style]))


def bullets(items):
    for t in items:
        story.append(Paragraph(t, S["bullet"], bulletText="•"))


def table(rows, widths, bold_first_col=False):
    data = []
    for r, row in enumerate(rows):
        data.append([Paragraph(str(c), S["cellb" if r == 0 or (bold_first_col and i == 0) else "cell"]) for i, c in enumerate(row)])
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [("GRID", (0, 0), (-1, -1), 0.5, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, 0), ACCENT_SOFT),
             ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
             ("LEFTPADDING", (0, 0), (-1, -1), 4.5), ("RIGHTPADDING", (0, 0), (-1, -1), 4.5)]
    style += [("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fafaf8")) for r in range(2, len(rows), 2)]
    t.setStyle(TableStyle(style))
    story.append(t)
    story.append(Spacer(1, 6))


def decisions(title, rows):
    story.append(KeepTogether([Paragraph(title, S["h2"])]))
    table([["Decision", "Alternatives considered", "Why this choice / trade-off accepted"]] + rows, [44 * mm, 40 * mm, 86 * mm], bold_first_col=True)


W = 170 * mm  # portrait text width

# ================================================================ COVER
story += [Spacer(1, 50 * mm), Paragraph("ResolveX", S["title"]),
          Paragraph("AI-Powered Incident Knowledge Base Assistant", S["subtitle"]),
          Paragraph("Architecture &amp; Design", ParagraphStyle("t2", parent=S["title"], fontSize=19, textColor=ACCENT)),
          Spacer(1, 6),
          Paragraph("<b>1. Architecture diagram</b> - a high-level view of the system and how data flows from the provided dataset to the "
                    "response to a user's query.<br/><b>2. Design</b> - the system design decisions taken and the trade-offs made.", S["subtitle"]),
          Spacer(1, 22 * mm)]
table([["Headline", "Value"],
       ["Knowledge base", "1,000 validated incidents · 50 failure patterns · 101 root causes · 10 categories"],
       ["Real data engineered", "46,606 ServiceNow tickets → 8 data-quality gates → SQLite warehouse (calibration)"],
       ["Retrieval quality (64 hand-written queries)", "Hit@1 0.966 · Hit@5 1.000 · nDCG@5 0.944"],
       ["Safety", "100% out-of-scope / injection refusal · 0% false refusal · 0 of 1,000 KB rows falsely flagged by guardrails"],
       ["Answering", "Grounded, cited fixes via free OpenRouter models; 4-level fallback ending in a trained ML answer selector (98.3% correct fix pattern)"],
       ["Rex chatbot", "Incident troubleshooter: Bayesian causes, information-gain questions, cited step-by-step fixes; the conversation travels with the ticket L1 → L2 → L3 → admin (100% of simulated conversations resolved)"],
       ["Streaming &amp; analytics", "Kafka event backbone (producers + consumer groups raising SLA / major-incident alerts); optimised SQL warehouse "
        "analytics over 46,606 real tickets (×13 faster with covering indexes); LangSmith tracing"],
       ["Engineering", "FastAPI + Next.js 16 · LangGraph + A2A agents · MCP server · SQLAlchemy ORM + Alembic · 11/11 evaluation gates in CI · 109 tests · CI"]],
      [55 * mm, 115 * mm])
story += [NextPageTemplate("landscape"), PageBreak()]

# ================================================================ 1. DIAGRAM (landscape)
story.append(Paragraph("1. Architecture diagram - from the provided dataset to the user's answer", S["h1"]))
if DIAGRAM.exists():
    from PIL import Image as PILImage
    iw, ih = PILImage.open(DIAGRAM).size
    maxw, maxh = 267 * mm, 168 * mm
    scale = min(maxw / iw, maxh / ih)
    story.append(Image(str(DIAGRAM), width=iw * scale, height=ih * scale))
story.append(Paragraph("Lane A runs offline (build time); lane B runs for every question; lane C is the workflow around it; "
                       "lane D streams every event through Kafka, analyses the real tickets in the SQL warehouse, runs the Rex troubleshooting chatbot and traces answers in LangSmith. "
                       "Numbers match the step-by-step walkthrough on the next pages. The diagram is also available as "
                       "docs/architecture.jpeg and docs/architecture.pdf.", S["small"]))
story += [NextPageTemplate("portrait"), PageBreak()]

# ================================================================ 1.1 DATA FLOW
P("1.1 How data flows, step by step", "h1")
P("A. Offline - turning the provided dataset into a searchable knowledge base", "h2")
table([["#", "Stage", "What happens", "Output"],
       ["1", "Source data", "The provided seed file (150 rows, but only 7 unique incidents duplicated 21-22 times, 85 rows with wrong categories), "
        "the real ServiceNow ITSM export (46,606 tickets, no free text) and the UCI incident event log.", "Raw files in data/raw"],
       ["2", "Data engineering (ETL)", "pipelines/itsm_etl.py extracts and profiles the ITSM export, cleans mixed date formats, negative durations, "
        "corrupted fields and translations, runs 8 data-quality gates and loads a SQLite warehouse.", "warehouse.db, quality report, calibration statistics"],
       ["3", "Dataset builder", "Fixes the seed labels, defines 50 failure patterns with 2-3 real root causes each, generates incidents in three "
        "writing voices calibrated to the real priority / SLA / duration distributions, and validates every row.", "1,000-incident KB (CSV + XLSX)"],
       ["4", "Ingestion", "Pydantic validation per row, normalisation, masking of personal data and secrets, one document per incident "
        "(title + symptoms + error + CI + root cause + fix + tags), content hash for incremental re-indexing.", "Clean documents"],
       ["5", "Indexing &amp; training", "(a) bge-small-en-v1.5 embeddings, (b) BM25 with an error-code-aware tokenizer, (c) triage classifier, "
        "resolution-time quantile models, SLA-risk model and the ML answer selector (fallback), with leakage-free features.", "Vectors, BM25 index, models"],
       ["6", "Stores", "ChromaDB vector store with metadata (NumPy fallback); index snapshot, models, metrics and model card on disk.",
        "Loaded by the API at start-up"]],
      [8 * mm, 28 * mm, 94 * mm, 40 * mm])

P("B. Online - answering a user's question", "h2")
table([["#", "Stage", "What happens"],
       ["7-9", "User → web → API", "The engineer signs in to the Next.js app (httpOnly session cookie). The web server proxies the call to FastAPI, "
        "which checks the JWT role, rate limit and logs a request id."],
       ["10", "Input guardrails", "Normalise (NFKC, invisible characters removed), length limit, refuse prompt-injection attempts, mask secrets "
        "(passwords, keys, tokens) and personal data before anything else sees the text."],
       ["11", "Query understanding", "Explicit filters are extracted from the sentence (\"P1\", \"in production\", \"last 3 months\"); domain synonyms "
        "expand the keyword query (\"maxed out\" → CPU saturation)."],
       ["12", "Hybrid retrieval", "BM25 top-50 and dense top-50 over the pre-filtered set: exact error codes and paraphrased symptoms are both found."],
       ["13", "Fusion &amp; rerank", "Reciprocal Rank Fusion (k = 60), cross-encoder rerank of the top 20, feedback boost from past votes, and at most "
        "two results per root cause so alternatives stay visible."],
       ["14", "Confidence gate", "A calibrated score (rerank logit + cosine). Below 0.40 the system refuses and offers \"propose a knowledge article\" "
        "instead of guessing."],
       ["15-16", "Grounded answer", "The top incidents (sanitised against planted instructions) go into prompt resolve-v1.4. The LLM gateway tries "
        "the cache and the free OpenRouter model chain; if no model answers, the ML answer selector serves the best documented fix; an egress "
        "filter guarantees nothing sensitive leaves the service."],
       ["17", "Validation &amp; output guard", "Every step must cite a retrieved incident (≥ 80% coverage); risky actions are tagged REVIEW REQUIRED "
        "and force escalation; the fix-accuracy score combines similarity, historical success, consensus and validation."],
       ["18", "Triage", "Category (TF-IDF + logistic regression blended with kNN), ITIL priority, team, support tier, SLA target, breach risk "
        "and a P50/P90 resolution-time estimate."],
       ["19", "Response", "Ranked incidents with \"why it matched\" scores, a cited step-by-step fix, likely root causes, badges, triage and "
        "which model answered (or which fallback level)."]],
      [11 * mm, 30 * mm, 129 * mm])

P("C. Workflow and enterprise layer", "h2")
table([["#", "Component", "Role"],
       ["20", "Agent workflow", "A LangGraph StateGraph runs 9 agents that talk over A2A (JSON-RPC tasks/send): evidence → triage → resolve → "
        "validate → L1 decision → RCA → L2 decision → L3 problem record, with conditional edges and checkpoints."],
       ["21", "Tickets &amp; escalation", "Tickets enter at L1 (P1 and security at L2), duplicates are detected, and escalation moves exactly one "
        "tier to the least-busy engineer with a handoff packet (RCA at L2, ITIL problem record at L3)."],
       ["22", "Knowledge governance", "Engineers propose articles; a curator agent checks duplicates, completeness, personal data, secrets and planted "
        "instructions; an admin approves; the article is appended and hot re-indexed within seconds (arrow back to step 4)."],
       ["23", "Continuous improvement", "Votes boost ranking, \"did the fix work?\" adjusts fix accuracy, low-confidence questions become AI-drafted "
        "articles for review, and an evaluation harness gates CI."],
       ["24", "Stores &amp; integrations", "workspace.db through the SQLAlchemy 2.0 ORM with Alembic migrations (SQLite WAL; Postgres via DATABASE_URL), warehouse.db and ChromaDB; an MCP server exposes 6 tools to "
        "AI assistants; a LangChain retriever and tools wrap the search."]],
      [11 * mm, 34 * mm, 125 * mm])

P("D. Streaming, analytics, Rex and observability", "h2")
table([["#", "Component", "Role"],
       ["25", "Kafka event backbone", "The API publishes every domain event (ticket lifecycle, knowledge approvals, query telemetry, feedback, guardrail "
        "triggers, audit, optionally logs) to Kafka topics, keyed by ticket number so each ticket's events stay in order. If the broker is down the "
        "events go to an equivalent local event log - users never notice. A replay producer streams real ServiceNow history."],
       ["26", "Consumer groups", "At-least-once consumers with committed offsets: a warehouse sink (idempotent on event id), a major-incident detector "
        "(sliding event-time window per category) and an SLA monitor (alerts at 80% of the SLA and at breach). Alerts are published back to Kafka "
        "and shown on the admin System page."],
       ["27", "Warehouse analytics (SQL)", "An analytics fact table with pre-computed columns, six covering indexes and ANALYZE statistics; CTEs and "
        "window functions (exact medians, LAG, rolling means, RANK over partitions); EXPLAIN QUERY PLAN proves index use (×13 faster than the raw "
        "table); a scikit-learn long-running-ticket model (ROC-AUC 0.66); results feed the Insights page."],
       ["28", "Rex troubleshooter", "A chatbot on every page and on each ticket. Retrieval gives cause probabilities; Rex asks at most two questions "
        "chosen by expected information gain, then guides the documented fix one cited step at a time; failed steps rule causes out. The conversation "
        "is stored with the ticket (ORM tables rex_conversations / rex_messages): L2 gets a catch-up and continues from the next untried step, L3 sees "
        "recurrence and drafts a problem record, admins turn it into a KB article or review knowledge gaps. ML intent classifier (92%), LangGraph turn graph, guarded."],
       ["29", "LangSmith", "One trace per question with a span per stage (retrieval, triage, each LLM call, the LangGraph workflow), inputs masked "
        "by the guardrails (Rex turns too); user ratings are attached to the trace; evaluation experiments over the 64-query dataset."]],
      [11 * mm, 34 * mm, 125 * mm])

P("1.2 Worked example", "h2")
P("<b>Question typed by an L1 engineer:</b> <i>\"Users are reporting that the application freezes when they try to open or update records "
  "and then says the request didn't complete.\"</i>")
bullets(["Guardrails pass (no injection, nothing to mask); no explicit filters in the sentence.",
         "BM25 matches \"update records\" / \"request\"; the dense model matches the <i>meaning</i> (blocked writes). RRF + rerank put "
         "<b>Row Lock Contention / Deadlocks</b> first; the diversity cap keeps an alternative root cause in the top 5.",
         "Confidence is well above 0.40, so a free OpenRouter model writes the fix; each step cites the INC-ids it came from, the validator "
         "confirms 100% citation coverage and marks the answer <b>Grounded</b>.",
         "Triage: <b>Database</b>, team <b>Database Administration (DBA)</b>, with SLA target, breach risk and P50/P90 time to fix.",
         "Or the engineer asks <b>Rex</b>: it asks whether it started after a change, the deadlock cause rises to ~74%, and Rex guides the "
         "fix one cited step at a time, recording what was tried.",
         "If the fix fails, the engineer escalates (from Rex or the ticket) L1 → L2 (handoff packet + RCA + Rex catch-up) → L3 (problem record). "
         "What finally worked is proposed as an article, curated, approved by an admin and becomes searchable for everyone."])

P("1.3 Technology by layer", "h2")
table([["Layer", "Technology"],
       ["Data engineering", "pandas, Pydantic, SQLite warehouse, 8 data-quality gates"],
       ["Retrieval", "rank_bm25, sentence-transformers (bge-small-en-v1.5, ms-marco MiniLM cross-encoder), ChromaDB"],
       ["Generation", "OpenRouter (OpenAI SDK) - nemotron-3-super → qwen → gemma → router, JSON mode, repair and quality gate"],
       ["ML", "scikit-learn (TF-IDF + logistic regression, gradient-boosted quantile regression and classifier), joblib"],
       ["Agents &amp; integrations", "LangGraph StateGraph, A2A (Agent Cards, JSON-RPC), LangChain retriever + tools, MCP server (stdio JSON-RPC)"],
       ["Service", "FastAPI, Pydantic v2, JWT (HS256) + PBKDF2, Prometheus metrics, JSON logs"],
       ["Frontend", "Next.js 16, React 19, TypeScript, Tailwind v4; ResolveX theme; Rex chat panel"],
       ["Database", "SQLAlchemy 2.0 ORM (typed models, relationships), Alembic migrations, SQLite WAL (Postgres-ready)"],
       ["Streaming", "Apache Kafka via kafka-python: keyed producer, consumer groups, replay producer; local event-log fallback"],
       ["Analytics", "SQLite warehouse: fact table, covering indexes, ANALYZE, CTEs and window functions, EXPLAIN QUERY PLAN; scikit-learn"],
       ["Observability", "LangSmith (traces, feedback, experiments), Prometheus metrics, JSON logs with request ids, audit log"],
       ["Operations", "Linux/PowerShell setup, start and stop scripts, Makefile, GitHub Actions CI, pytest, ruff"]],
      [38 * mm, 132 * mm])
story.append(PageBreak())

# ================================================================ 2. DESIGN
P("2. Design - decisions and trade-offs", "h1")
P("Guiding goals: engineers describe problems vaguely <i>and</i> paste exact error codes; answers must be trustworthy and cite evidence; "
  "the service must keep working when an LLM fails; it must run on a laptop CPU at zero cost; and another person must be able to run and test it.")

decisions("2.1 Data", [
    ["Rebuild the knowledge base instead of indexing the 150-row file as-is", "Index the seed unchanged",
     "The seed has 7 unique incidents duplicated ~21×, and 85 rows had wrong categories: search would return five identical documents and the "
     "classifier would learn label noise. <i>Trade-off:</i> 850 rows are synthetic - mitigated by real root causes, three writing voices, "
     "distributions calibrated on 46,606 real tickets, and hand-written (not templated) evaluation queries."],
    ["Use the real ServiceNow export for calibration, via a proper ETL", "Hard-coded statistics; ignore it", "It has no free text so it cannot be searched, "
     "but it gives reproducible priority mix, heavy-tailed durations and SLA behaviour, with explicit data-quality evidence."],
    ["One incident = one chunk", "Fixed-size chunking", "Incidents are ~100-150 words; splitting would separate a symptom from its fix and hurt both retrieval and grounding."],
    ["Document = symptoms first, then error, CI, root cause, fix, tags", "Symptoms only", "Users type symptoms; including the fix lets "
     "\"how do I rotate the VPN certificate\" match too."],
])
decisions("2.2 Retrieval", [
    ["Hybrid BM25 + dense embeddings", "Dense only; BM25 only", "The ablation shows each misses different queries: BM25 wins on error codes (ORA-00060, x509), dense on paraphrases."],
    ["Reciprocal Rank Fusion (k = 60)", "Weighted score sum", "No score normalisation or tuning; robust to BM25 vs cosine scale differences."],
    ["Cross-encoder rerank of the top 20 (MiniLM)", "No rerank; bge-reranker-base; LLM rerank", "Largest single gain (Hit@1 0.90 → 0.95) for ~300 ms on CPU. "
     "bge-reranker-base gave +1.7 pts but ~12× the CPU and broke calibrated refusal; an LLM rerank would add seconds and cost."],
    ["bge-small-en-v1.5 embeddings", "all-MiniLM-L6-v2; paid embeddings", "Strong retrieval quality for its size, free and offline; MiniLM and TF-IDF-LSA are automatic fallbacks."],
    ["ChromaDB embedded (NumPy fallback)", "FAISS, pgvector, Qdrant", "Persistent, native metadata filters, zero operations. At 1k documents brute force is equally fast. pgvector/Qdrant is the production path."],
    ["Pre-filtering + conservative self-query extraction", "Post-filtering; LLM query parsing", "Guarantees top-k comes from the allowed set; deterministic and free - only explicit phrases become filters, so recall is never silently lost."],
    ["Query expansion on the keyword query only", "LLM query rewriting", "Instant and explainable; Hit@1 0.948 → 0.966. The reranker still judges the original question."],
    ["Diversity cap (≤ 2 per root cause) + bounded feedback boost", "Pure relevance; learning-to-rank", "Engineers see alternative causes; votes help without letting a few clicks dominate."],
    ["Calibrated confidence with refusal below 0.40", "Raw reranker probability", "Raw sigmoids were badly calibrated. The blend of rerank logit and cosine separates in- and out-of-scope cleanly: 100% refusal, 0% false refusal."],
])
decisions("2.3 LLM layer", [
    ["OpenRouter with free models, chosen by a benchmark", "A single paid model", "Zero cost with measured quality; one key, many providers, native model-list fallback. "
     "<i>Trade-off:</i> free models take 10-40 s; a paid model is one .env line away."],
    ["4-level fallback: cache → OpenRouter model list → app-side chain → ML answer selector, plus circuit breaker and 75 s budget",
     "Fail when the LLM fails; another LLM as the last resort", "L1-L2 already fail over across models; the last level must work when no LLM does "
     "(quota, outage). A gradient-boosting selector trained on the KB serves the documented fix: 98.3% correct pattern vs 89.7% for the old rule. "
     "Grounded by construction but less fluent than an LLM."],
    ["Live LLM chain check (script + admin button) with plain-language diagnosis", "Guess from logs", "\"Is the LLM working?\" gets a provable "
     "answer in seconds: it showed the free daily quota was exhausted while the ML fallback kept answering correctly."],
    ["JSON output contract with repair and a quality gate", "Free-text answers", "Citations can be checked mechanically; an unparseable reply moves to the next model."],
    ["Versioned prompt (resolve-v1.4) logged with every answer", "Unversioned prompt", "Enables A/B comparison and reproducible evaluation."],
])
decisions("2.4 Triage and prediction", [
    ["TF-IDF + logistic regression blended 60/40 with a kNN vote", "LLM zero-shot for every ticket", "Instant and free; the LLM is used only when blended confidence < 0.55."],
    ["Priority from predicted impact × urgency (ITIL matrix) + high-impact rules", "Predict priority directly from Impact/Urgency fields",
     "Using the recorded Impact/Urgency is target leakage (a reference notebook's 98.5% came from it). We optimise P1/P2 recall instead."],
    ["Quantile gradient boosting (P50/P90), time-based split", "Mean regression, random split", "Resolution time is heavy-tailed; a range is honest, and a time split mimics production."],
    ["Only fields known when the ticket opens", "Use reassignment/reopen counts", "They are the strongest predictors but only known afterwards (leakage)."],
])
decisions("2.5 Quality, safety and guardrails", [
    ["Explainable fix-accuracy score", "A single LLM confidence number", "0.35 similarity + 0.25 historical success + 0.20 consensus + 0.20 validation, ±0.15 from \"did the fix work?\" feedback; every component is shown."],
    ["Rule-based validation + optional LLM judge on a different model", "LLM judge always on", "Rules are free and deterministic; the judge doubles cost and latency, so it is optional."],
    ["Layered guardrails: input, KB context, egress, output, storage, curator", "A single prompt instruction", "Each layer covers a different risk (user text, planted instructions in articles, "
     "data leaving to a third-party LLM, dangerous commands). Measured: 0 false positives on 1,000 KB rows; covered by 26 tests."],
    ["Risky steps tagged REVIEW REQUIRED and forced to escalate", "Block the answer", "Destructive actions are sometimes the right fix; a human approval step (ITIL change) is safer than hiding them."],
])
decisions("2.6 Agents and workflow", [
    ["Model L1/L2/L3 support as agents", "One monolithic function", "Tiered support is a multi-actor process; agents make handoffs explicit, auditable and testable."],
    ["LangGraph StateGraph for control flow, A2A messages between agents, native orchestrator as fallback", "Hand-written loop only; LangChain AgentExecutor",
     "Typed shared state, explicit conditional edges, checkpoints and a drawable graph; A2A keeps agents interoperable. Decisions are identical on both engines (tested)."],
    ["Handoff decisions are rules, not LLM calls", "Let an LLM decide escalation", "Deterministic policies are testable and explainable; LLMs are used only where language is needed."],
    ["MCP server as a thin REST client (protocol implemented directly)", "Official SDK in-process", "No model loading in the MCP process; works with any MCP client (the SDK was not installable on this network)."],
])
decisions("2.7 Enterprise layer", [
    ["Two roles (engineer, admin) + a tier per engineer", "One role per tier; no login", "Moving an engineer from L1 to L2 is one field; escalation becomes real queue movement."],
    ["Tickets enter at L1 (P1/security at L2); escalate exactly one tier to the least-busy engineer", "Jump to the predicted tier", "Mirrors ITIL service-desk practice; every hop is accountable and carries a packet."],
    ["Engineers propose, a curator agent pre-checks, admins approve", "Anyone publishes", "Keeps the knowledge base trustworthy while keeping review fast."],
    ["Hot re-index after approval (incremental embedding + atomic engine swap)", "Nightly batch", "New knowledge is searchable in seconds; the old engine serves until the swap."],
    ["JWT (HS256) + PBKDF2 in the standard library", "OAuth2 / SSO provider", "Zero dependencies for the capstone; the production path is OIDC SSO with the same roles."],
])
decisions("2.8 Data stores and operations", [
    ["SQLAlchemy 2.0 ORM + Alembic over SQLite (WAL, indexed) for operational data + ChromaDB for vectors", "Raw sqlite3 SQL; Postgres + Redis now",
     "Typed models and relationships instead of SQL strings; versioned migrations; zero operations for a single instance, and one DATABASE_URL moves "
     "the same code to Postgres for multi-instance production."],
    ["Build index and models during setup / first start", "Commit binary artefacts", "Reproducible from source; incremental re-embedding by content hash keeps rebuilds fast."],
    ["Secrets only via .env (git-ignored); keys never logged or shown", "Keys in config files or code", "The gateway, OpenRouter and LangSmith keys never enter code, git, logs or API responses; the admin System page shows only whether a key is configured."],
    ["Evaluation harness with an 11-gate scorecard enforced in CI; tests never call the real LLM", "Manual testing", "Regressions are caught automatically without spending quota or depending on the network."],
])

decisions("2.9 Rex, streaming, analytics and LLM observability", [
    ["Rex is a troubleshooter, not a Q&amp;A bot", "Chat that repeats page lookups (ticket status, queue)", "Those facts are one click away on the pages; "
     "narrowing the cause and guiding the fix step by step is what the pages cannot do."],
    ["Conversation stored per ticket and shared across tiers", "Per-user chat memory", "The handoff is the conversation itself: L2/L3 continue where the "
     "previous tier stopped, nothing is repeated, admins turn it into knowledge."],
    ["Bayesian cause probabilities + information-gain questions + documented, cited steps", "Fixed script; LLM-generated steps", "Asks only when it "
     "helps (0.45 questions per conversation), grounded by construction, instant, works without an LLM; 100% of simulated conversations resolved."],
    ["Domain events on Kafka, keyed by ticket number", "Consumers polling the databases; webhooks", "Decouples the fast API from alerting and analytics; "
     "any new consumer subscribes without API changes; per-ticket ordering; the log is replayable."],
    ["Publishing never fails a request; Kafka down → local event log with the same semantics", "Fail the request; require a broker",
     "The incident service must stay up when the analytics backbone is down; everything also runs on a laptop and in CI."],
    ["At-least-once consumers + idempotent sink, event-time alerts", "Exactly-once transactions; processing time", "Simple and broker-agnostic; "
     "duplicates are harmless; replayed history produces the same alerts as live data."],
    ["SQLite warehouse + optimised SQL instead of Spark", "Apache Spark (tried: batch + Structured Streaming)", "46,606 rows: ~4 s in SQLite vs ~55 s "
     "for Spark plus a JVM and Hadoop binaries. Removed as over-engineering; covering indexes on a fact table give ×13; the standard SQL ports to a "
     "warehouse if volume grows."],
    ["Long-running-ticket model reported with its baseline (AUC 0.663; accuracy 0.772 vs 0.759)", "Report accuracy only", "Honest: long runtimes "
     "are hard to foresee at open time; the value is the ranking (AUC)."],
    ["LangSmith spans with masked inputs; user feedback attached to traces", "No tracing; raw uploads", "Per-stage visibility of every answer "
     "with the same privacy guarantees as the egress guardrail; a no-op without a key."],
])

P("2.10 Measured results", "h2")
table([["Metric", "Result", "How measured"],
       ["Hit@1 / Hit@5 / nDCG@5", "0.966 / 1.000 / 0.944", "64 hand-written evaluation queries (paraphrases, error codes, brief samples)"],
       ["Out-of-scope + injection refusal", "100%", "Off-topic and malicious queries in the evaluation set"],
       ["False refusal", "0%", "In-scope queries wrongly refused"],
       ["Citation coverage", "100% of steps", "LLM and ML-fallback answers on the evaluation set"],
       ["ML fallback", "98.3% correct fix pattern (rule 89.7%)", "Unseen hand-written queries; CV selection accuracy 0.727 vs 0.582"],
       ["Rex", "100% resolved · 98.3% first cause right · 1.07 steps", "Simulated conversations over 58 eval queries; intents 92% on 25 held-out phrasings"],
       ["Guardrail false positives", "0 of 1,000 KB rows", "Injection patterns run over the whole knowledge base"],
       ["Retrieval latency", "p95 < 500 ms on CPU", "Search + rerank; LLM answers add 10-40 s on free models"],
       ["Warehouse analytics", "46,606 rows in ~4 s; ×13 with covering indexes", "SQL medians = pandas (≤ 0.1 h); model ROC-AUC 0.663"],
       ["Stream processing", "5,835 events → 117 major-incident + 1,642 SLA alerts", "3,000 real tickets replayed through the event bus"],
       ["Quality gates", "11 / 11 passing", "python -m app.evaluation.run_eval --gate (CI)"],
       ["Automated tests", "109 passing", "Unit, system, workspace (ORM), graph, guardrail, streaming, analytics, Rex and fallback tests"]],
      [48 * mm, 36 * mm, 86 * mm])

P("2.11 Limitations and production path", "h2")
table([["Area", "Now (capstone)", "Production"],
       ["Data", "1,000 incidents (850 synthetic, calibrated)", "Real closed tickets with resolution notes; the builder becomes a cleaning pipeline"],
       ["Ingestion", "Batch CSV + hot re-index of approved articles", "ServiceNow/Jira webhooks or a stream, incremental upsert (already hash-based)"],
       ["Vector DB / cache", "ChromaDB embedded, in-process cache and rate limiter", "pgvector or Qdrant, Redis"],
       ["Operational DB", "SQLAlchemy ORM on SQLite (WAL)", "Same ORM on Postgres (DATABASE_URL + alembic upgrade head)"],
       ["Identity", "Built-in JWT accounts", "SSO (OIDC) with the same role model"],
       ["LLM", "Free models, 10-40 s", "Paid model or self-hosted for lower latency; online A/B of prompt versions and drift monitoring"],
       ["Streaming", "Single-broker Kafka", "3-broker cluster with replication and a schema registry"],
       ["Rex conversations", "Stored in the operational DB", "Already multi-replica safe once the DB is Postgres"]],
      [28 * mm, 62 * mm, 80 * mm])


# ---------------------------------------------------------------- page templates
def decorate(canvas, doc):
    canvas.saveState()
    if doc.page > 1:
        w, _ = canvas._pagesize
        canvas.setFont(BODY, 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, "ResolveX - Architecture & Design")
        canvas.drawRightString(w - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.setStrokeColor(LINE)
        canvas.line(18 * mm, 13 * mm, w - 18 * mm, 13 * mm)
    canvas.restoreState()


pw, ph = A4
lw, lh = landscape(A4)
doc = BaseDocTemplate(str(OUT), pagesize=A4, title="ResolveX - Architecture & Design",
                      author="ResolveX project", subject="Architecture diagram and design decisions")
doc.addPageTemplates([
    PageTemplate("portrait", [Frame(20 * mm, 17 * mm, pw - 40 * mm, ph - 33 * mm, id="p")], onPage=decorate, pagesize=A4),
    PageTemplate("landscape", [Frame(14 * mm, 15 * mm, lw - 28 * mm, lh - 27 * mm, id="l")], onPage=decorate, pagesize=landscape(A4)),
])
doc.build(story)
print(f"written {OUT}")
