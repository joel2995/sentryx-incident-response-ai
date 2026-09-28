# AI-Powered Incident Knowledge Base Assistant — Complete Project Plan

> Prodapt capstone, Project 1. This is the end-to-end plan: requirements, data, architecture, every task (weighted as in the brief), the extra "AI-engineer level" work, evaluation, delivery and the demo script.

---

## 0. TL;DR

We are building a **retrieval-augmented incident assistant as a microservice**. It works like this:

1. A support engineer describes a problem in plain English.
2. **Hybrid retrieval** (BM25 + dense vectors, merged with RRF), **metadata filters** and a **cross-encoder reranker** find the most similar past incidents.
3. An **LLM on OpenRouter**, backed by a **3-level fallback chain**, writes a resolution **grounded in and cited to** those incidents.
4. **Agents that talk over A2A** handle **triage** (category, priority, routing), **resolution-time and SLA-risk prediction**, **root-cause analysis**, **fix-accuracy scoring**, **LLM validation** and **L1 → L2 → L3 handoff**.
5. It is **evaluated** on a labelled query set with retrieval, generation, triage and latency metrics, it **learns from feedback**, and it ships with a **Streamlit UI**, Docker, tests, CI and full documentation.

| Brief task | Weight | What we deliver |
|---|---|---|
| T1 Data preparation and knowledge base | 20% | Cleaned and enriched 1,000-row KB, preprocessing pipeline, Chroma and BM25 indexes, data-quality report |
| T2 Hybrid retrieval, filtering, resolution | 25% | `/search` and `/resolve` APIs, hybrid + RRF, metadata filters, grounded LLM answer with citations, OpenRouter fallback |
| T3 Triage and advanced intelligence | 25% | Classifier, router, escalation, reranker, resolution-time/SLA models, fix-accuracy score, LLM validator, L1–L3 handoff, A2A agents, RCA |
| T4 Evaluation, feedback, UI | 20% | Eval harness (Hit@k, MRR, nDCG, faithfulness, F1, MAE, latency), ablation table, feedback loop, Streamlit app |
| T5 Architecture, docs, demo | 10% | Architecture diagram (PDF/JPEG), design doc with trade-offs, README, 10-minute demo |

---

## 1. Problem statement and requirements

### 1.1 Problem
IT support teams handle the same incidents over and over: server crashes, DB timeouts, auth failures, network outages, configuration errors. The fix already exists somewhere in thousands of old tickets, but engineers search by keyword, and that fails when the query is vague ("the system is struggling this morning"). This costs **MTTR**, **SLA breaches** (≈37% of incidents miss SLA in the reference ServiceNow log) and **unnecessary reassignments** (mean 1.1, max 46 per ticket in ITSM_data).

### 1.2 Functional requirements (from the brief)
| ID | Requirement | Task |
|---|---|---|
| FR1 | Prepare incident data into a searchable KB (descriptions + resolutions) and document preprocessing/indexing | T1 |
| FR2 | Natural-language query → relevant past incidents using **semantic and keyword** search | T2 |
| FR3 | **Metadata filters** (category, priority, CI, environment, region, date, tier…) | T2 |
| FR4 | **Resolution suggestion grounded** in retrieved incidents | T2 |
| FR5 | **API** exposing the core capability | T2 |
| FR6 | **Classify, route, escalate** incidents | T3 |
| FR7 | Reranking, resolution-time prediction, fix-accuracy assessment, LLM-based validation, L1–L3 handoff, A2A communication, root-cause analysis | T3 |
| FR8 | Evaluate retrieval and resolution quality on representative queries, with documented metrics and results | T4 |
| FR9 | Simple front-end plus a **feedback mechanism** for continuous improvement | T4 |
| FR10 | Architecture diagram (JPEG/PDF), design doc (decisions and trade-offs), executable microservice, README with setup and sample usage, 10-minute panel demo | T5 |

### 1.3 Non-functional requirements (the "enterprise" bar)
| Area | Target |
|---|---|
| Latency | `/search` p95 < 500 ms (CPU); `/resolve` p95 < 6 s including the LLM |
| Availability | The service **never fails because an LLM fails**: 3-level fallback ending in a deterministic extractive answer |
| Security | API key only in `.env` or a secret store (never committed), service-level `X-API-Key` auth, rate limiting, input size limits, PII redaction before any LLM call, prompt-injection guard |
| Observability | Structured JSON logs with request IDs, `/metrics` (Prometheus), per-call LLM model/latency/tokens/cost, optional Langfuse tracing |
| Reproducibility | Fixed seeds, pinned dependencies, one-command build (`make all` / `docker compose up`) |
| Quality | Tests for ingestion, retrieval, fallback and API contracts; CI with ruff and pytest plus an **evaluation gate** (fail the build if Hit@5 regresses) |
| Explainability | Every answer cites incident IDs and shows why each result matched (BM25 terms, semantic score, rerank score) |

### 1.4 Actors and sample questions (from the brief — these must work in the demo)
1. "The system seems to be struggling to keep up with requests this morning…" → `PERF-02` (peak-load saturation / autoscaling)
2. "The application sometimes freezes when trying to open or update records… request didn't complete" → `DB-02` (row locks / deadlocks)
3. "Unable to access the company network remotely… credentials correct… denied from home" → `NET-01` (VPN authorization / cert / license)
4. "Runs fine after a restart but slows down and becomes unresponsive" → `APP-01` (memory leak)

All four are wired into the dataset (`pattern_id`) and the eval set (`query_type = brief_sample`).

---

## 2. Data: sources, insights and the 1,000-row knowledge base

### 2.1 What we were given
| Source | Size | What it is | Usefulness |
|---|---|---|---|
| `incident_response_dataset_150_rows.xlsx` | 150 × 7 | Media Asset, Category, Ticket ID, Incident ID, Incident Details, Description, Solution | Seed KB. Has text, but see the insights below |
| `ITSM_data.csv` (ITSM-Incident-Management zip) | 46,606 × 25 | Real ServiceNow tickets for "ABC Tech": CI, WBS, impact/urgency/priority, reassignments, open/resolve/close times, closure codes | **No free-text description or resolution.** Used for **statistical calibration** (priority mix, resolution-time distribution, reopen and reassignment rates) |
| UCI Incident event log (ML-Incident-Management zip, notebook) | 141,712 events / 24,985 closed incidents × 36 | ServiceNow audit log: state, reassign/reopen counts, made_sla, priority, symptom, close code | SLA behaviour and feature-importance insights |

### 2.2 Insights (what we found and what we do about it)

**Seed file (150 rows): "clean" but not usable as-is**
- **Only 7 unique incidents.** 143 of 150 rows are exact duplicates of each other on content (same Category, Details, Description and Solution); only Asset/Ticket/Incident IDs differ. A retriever returns five identical results, and any evaluation is meaningless.
- **Category labels are shifted.** "Encoding Crash" is labelled *Security*, "Unauthorized Access Attempt" *Performance*, "High CPU Usage" *Database*, "Database Timeout" *Hardware*. That is 4 clearly wrong labels (85 rows). "Slow Delivery" (CDN cache miss) is refined from Application to Performance, and "Streaming Failure" from Network to Media Pipeline, giving **128 rows recategorised**. A classifier trained on the raw labels would learn noise.
- Descriptions are 6–8 words with one-line solutions and no root cause, priority, timestamps or routing. This is not enough for triage, time prediction or RCA.
- **Action:** keep all 150 IDs and original text for traceability (`seed_original_*`), correct the category, map each row to a failure pattern and enrich it.

**ITSM_data.csv (real-world calibration)**
- Priority is heavily skewed to low: P4 50.2%, P5 36.5%, P3 11.8%, P2 1.5%, P1 < 0.1%. Impact `NS` (1,380 rows) leaves Priority null, and Urgency has an inconsistent label (`5 - Very Low`).
- **Resolution time is heavy-tailed.** Median hours by priority: P2 3.1, P3 3.1, P4 5.2, P5 40.7, but the means are 225–695 h. So we model it log-normal and predict quantiles (P50/P90), not the mean.
- Data-quality traps: mixed date formats (`5/2/2012 13:32` vs `29-03-2012 12:36`), **3,811 negative durations** (resolved before opened), corrupted `Handle_Time_hrs` ("3,87,16,91,111"), Dutch labels (`Omgeving`, `Overig`, `Kwaliteit van de output`). These are documented as reasons we don't train directly on the raw file.
- Reopen rate 4.9%. Reassignments: mean 1.13, median 0, max 46.
- The original notebook reports 98.5% priority accuracy with Random Forest. Impact and Urgency determine Priority, so this is **target leakage**. We derive priority from the ITIL matrix and do not claim that as ML.

**UCI event log (process insights)**
- 36.6% of closed incidents missed SLA. **P1/P2 almost always miss** (265/271 and 406/408 missed), and **reopened incidents miss SLA 75%** of the time.
- `sys_mod_count` and reassignments are the strongest predictors of closure code. These are *post-hoc* signals, so we exclude them from any model that predicts at ticket-open time (a leakage-aware feature design talking point).

### 2.3 The enriched knowledge base (built — `data/processed/incident_kb_1000.*`)
**Why 1,000 rows:** 50 distinct failure patterns × ~20 incidents each. That gives the classifier enough examples per class (≥19), 2–3 root causes per pattern for RCA and fix-accuracy features, room for meaningful Recall@k/nDCG, and it still embeds in seconds on a CPU. Much more synthetic data adds near-duplicates, not information.

| Stat | Value |
|---|---|
| Rows | **1,000** (150 enriched seed rows + 850 synthetic) |
| Categories | 10 (Storage, Application, Security, Performance, Database, Hardware, Network, Access Management, Configuration, Media Pipeline), ~95–108 each |
| Failure patterns | 50 (19–25 rows each); 7 come from the seed |
| Distinct root causes / KB articles | 101 |
| Priority mix | P1 4.3% · P2 13.8% · P3 33.9% · P4 48.0% (low-heavy, like ITSM) |
| SLA met | 69.5% overall; P1 ≈48% → P4 ≈81% (P1/P2 miss most, as in UCI) |
| Reopen rate | 5.2% (ITSM: 4.9%) |
| Tiers | L1 240 · L2 664 · L3 96 |
| Descriptions | 100% unique, ~31 words each, three voices (vague user voice / monitoring-alert voice / terse ticket) |
| Nulls in required fields | 0. Timestamps are consistent (opened < resolved ≤ closed) |

**Schema (42 columns)** — the full data dictionary is in the workbook's *Data Dictionary* sheet:
`incident_id, ticket_id, source, pattern_id, root_cause_id, kb_article_id, category, subcategory, incident_title, short_description, description, error_message, ci_name, ci_type, ci_category, environment, region, contact_type, impact, urgency, priority, assignment_group, support_tier, assigned_to, status, opened_at, resolved_at, closed_at, resolution_time_hrs, sla_target_hrs, made_sla, reassignment_count, reopen_count, root_cause, resolution_summary, resolution_steps, workaround, resolution_notes, closure_code, tags, seed_original_category, seed_original_description`

This covers the brief's key fields: `incident_state→status`, `impact`, `urgency`, `priority`, `description`, `assigned_to`, `resolution_notes`.

**How it was generated** (`scripts/build_dataset.py` + `scripts/patterns.py`, deterministic seed 42):
1. Clean the seed: trim whitespace, correct categories, map to patterns.
2. The pattern catalogue holds symptoms, exact error strings, root causes, ordered resolution steps, workaround, routing group, default tier, severity and closure code.
3. Text is composed from randomly sampled symptoms, error, scope, trigger and voice. Uniqueness is enforced.
4. Metadata: ITIL impact × urgency gives priority; non-prod environments are capped at P3; P1 is never routed to L1.
5. Timeline: business-hours weighted open time. Resolution time is log-normal with a median per priority × tier factor, inflated by reassignments and reopens. SLA is computed from targets P1 4h / P2 8h / P3 24h / P4 72h.
6. **Validation gates** (the build fails if any is violated): unique IDs, unique descriptions, no nulls, time ordering, exact row count.
7. Outputs: CSV, XLSX (KB + Data Dictionary + Pattern Catalogue + Eval Queries), `eval_queries.csv` (64 queries) and `data_quality_report.json`.

**Honesty note for the panel:** 850 rows are synthetic, calibrated on real ServiceNow distributions. Eval queries are **hand-written paraphrases, not generated from the templates**, so retrieval scores are not inflated by template overlap. Optional stretch goal (P2): an LLM paraphrase pass (`--paraphrase`) through OpenRouter to diversify wording further, gated by embedding-similarity dedup (cosine > 0.95 is dropped).

---

## 3. Architecture

### 3.1 Data-to-response flow
```
                ┌──────────────────────── OFFLINE (ingestion) ────────────────────────┐
 seed xlsx ─┐   │ validate → clean → enrich → PII scrub → build "document" text        │
 ITSM stats ┼──►│   doc = title + description + error + root_cause + resolution_notes  │
 UCI stats ─┘   │ ├─► BM25 index (rank_bm25, pickled)                                  │
                │ ├─► Embeddings (bge-small-en-v1.5) ─► ChromaDB (+ metadata)          │
                │ └─► ML models: triage clf, resolution-time quantile GBM, SLA-risk     │
                └──────────────────────────────────────────────────────────────────────┘
                ┌──────────────────────── ONLINE (FastAPI) ───────────────────────────┐
 user query ──► │ guardrails (length, injection, PII redaction, OOD check)             │
 (UI / API)     │ ─► Triage Agent (category, priority, group, tier, SLA risk, ETA)     │
                │ ─► Retrieval: BM25 top-50 ∥ dense top-50 (+ metadata filters)        │
                │      ─► RRF fusion ─► cross-encoder rerank ─► feedback boost ─► top-k│
                │ ─► Resolver Agent (OpenRouter LLM, cited, JSON) ── fallback chain ──┐│
                │ ─► Validator Agent (groundedness / citations / safety)              ││
                │ ─► Fix-accuracy score ─► RCA Agent (if L2/L3) ─► Handoff packet     ││
                │ ─► response + trace  ─► feedback store (SQLite) ─► learning loop     ││
                └──────────────────────────────────────────────────────────────────────┘
```
Deliverable: `docs/architecture.pdf` and `.jpeg`, drawn in draw.io/Excalidraw with the same boxes as above, colour-coded by offline / online / agents / storage / external (OpenRouter).

### 3.2 Tech stack and decisions (the design doc expands each with trade-offs)
| Concern | Choice | Why / trade-off |
|---|---|---|
| API | **FastAPI** + Pydantic v2 + Uvicorn | Async, OpenAPI docs for free, typed contracts. Flask is simpler but has no validation or async |
| Embeddings | **`BAAI/bge-small-en-v1.5`** (384-d, local) · fallback `all-MiniLM-L6-v2` | Free, offline, fast on CPU, strong on MTEB retrieval. API embeddings cost money and add network latency |
| Vector DB | **ChromaDB** (persistent, local) | Native metadata `where` filters, zero ops. FAISS is faster at scale but has no filters; pgvector is better for production scale → future work |
| Keyword | **rank_bm25** (BM25Okapi) with tokeniser that keeps error codes (`ORA-00060`, `x509`, `502`) | Dense models miss exact error codes; BM25 nails them |
| Fusion | **Reciprocal Rank Fusion** (k=60) | Score-scale free, robust. Weighted sum needs score normalisation and tuning |
| Reranker | **`cross-encoder/ms-marco-MiniLM-L-6-v2`** on the top 30 | +quality for ~80 ms. `bge-reranker-base` is better but slower (configurable) |
| LLM gateway | **OpenRouter** (OpenAI-compatible API) | One key, many models, **native model fallback**, cost visibility |
| Orchestration | Lightweight agent orchestrator (state machine) with **A2A-style messages**; LangGraph optional | Explicit, debuggable, no framework lock-in |
| ML | scikit-learn (TF-IDF + LogisticRegression, calibrated) + LightGBM/GBR quantile regression | Small data → classic ML beats fine-tuning; fast and explainable |
| Feedback store | SQLite (SQLAlchemy) → Postgres in prod | Zero setup |
| UI | **Streamlit** (multi-page) | Fastest route to a polished demo. React is nicer but takes days |
| Packaging | Docker + docker-compose, Makefile, GitHub Actions | One-command run for the panel |

---

## 4. OpenRouter integration — API key, security and fallback (must-have)

### 4.1 Key handling
- `.env` (git-ignored) holds `OPENROUTER_API_KEY=sk-or-v1-...`. `.env.example` is committed with placeholders only.
- Loaded via `pydantic-settings` (`app/core/config.py`) as a `SecretStr`, so it is never logged or printed (`repr` shows `**********`).
- Startup check: if the key is missing, the service **still starts** in `LLM_MODE=offline` (extractive answers) and logs a warning; `/health` reports `llm: "disabled"`.
- Requests to `https://openrouter.ai/api/v1/chat/completions` go through the `openai` SDK with `base_url` set, plus headers `HTTP-Referer` and `X-Title: Incident KB Assistant` (OpenRouter app attribution).
- A pre-commit hook (`detect-secrets` / `gitleaks`) blocks accidental key commits. Keys are rotated after the demo.

### 4.2 Fallback chain (three layers + cache)
```
L0  Response cache (hash of prompt+model) ─ hit → return (0 cost)
L1  OpenRouter request with  models=[PRIMARY, FALLBACK_1, FALLBACK_2]   ← OpenRouter-side routing fallback
      timeout 20s, retries 2 with exponential backoff + jitter (tenacity) on 429/5xx/timeout
L2  App-side chain: if L1 still fails → try LLM_FALLBACK_MODELS one by one (e.g. a :free model)
      circuit breaker: after 3 consecutive failures, skip LLM for 60s
L3  Deterministic extractive fallback (no LLM): compose answer from top-3 incidents'
      resolution_steps ranked by fix-accuracy score, clearly labelled "LLM unavailable – extractive"
```
- Models are **configurable in `.env`**, never hard-coded. Suggested defaults (check current names and prices at openrouter.ai/models before the demo): primary `openai/gpt-4o-mini`; fallbacks `google/gemini-2.0-flash-001`, `meta-llama/llama-3.3-70b-instruct:free`.
- Every response carries `llm_meta: {model_used, fallback_level, latency_ms, prompt_tokens, completion_tokens, est_cost_usd}`. This is shown in the UI and is great for the demo ("I'll kill the network — watch it degrade gracefully").
- A malformed JSON reply is repaired once (reparse → ask the model to fix → drop to L3).
- Tests: mock 429/500/timeout and assert each fallback level is hit (`tests/test_llm_fallback.py`).

### 4.3 Prompting
- System prompt: senior SRE persona. **Answer only from the provided incidents.** Cite `[INC-xxxx]` after every step. Reply "insufficient evidence" if the context doesn't cover the question. Output JSON matching `ResolutionSuggestion` (summary, likely_root_causes[], steps[{action, citations[]}], workaround, escalate: bool, confidence).
- Context is compact: for each of the top-k incidents, the title, description, root cause, steps and outcome (made_sla, reopened), about 1.5k tokens in total.
- Temperature 0.1. Prompts are versioned in `app/llm/prompts/*.md` so they can be A/B tested in the eval.

---

## 5. Task-by-task implementation plan

### Task 1 — Data preparation and knowledge base (20%)
| Step | Detail | Output |
|---|---|---|
| 1.1 | Data profiling notebook `notebooks/01_eda.ipynb`: the insights from §2.2 with charts (dupes, label shift, priority mix, resolution-time histogram on log scale, SLA by priority) | EDA notebook + figures for the deck |
| 1.2 | `scripts/build_dataset.py` (**done**) → 1,000-row KB + quality report | `data/processed/*` |
| 1.3 | `app/ingestion/pipeline.py`: load → Pydantic row validation → normalise text (unicode, whitespace, lower for BM25) → **PII redaction** (emails, IPs, phone numbers; regex or Presidio) → build `document` field → chunking (one incident = one chunk; incidents are short, so we don't split, and we explain why) | Clean docs |
| 1.4 | Indexing: BM25 (custom tokenizer that keeps `ORA-00060`, `HTTP 502`, `x509`), embeddings in batches of 64 → Chroma collection `incidents` with metadata (category, priority, env, region, ci_type, tier, opened_at as epoch, made_sla, pattern_id) | `storage/chroma/`, `storage/bm25.pkl` |
| 1.5 | Idempotent re-index (content hash per doc; only changed rows are re-embedded) and `POST /admin/reindex` | Incremental ingestion |
| 1.6 | `docs/data_preparation.md`: preprocessing and indexing decisions | Documentation |

### Task 2 — Hybrid retrieval, filtering and resolution assistance (25%)
| Step | Detail |
|---|---|
| 2.1 | `DenseRetriever` (Chroma query + `where` filter), `SparseRetriever` (BM25 + post-filter on metadata) |
| 2.2 | `HybridRetriever`: both top-50 → **RRF** → dedupe by `pattern_id + root_cause` for diversity (MMR-lite) → top-30 to the reranker |
| 2.3 | **Filters**: category, subcategory, priority[], environment, region, ci_type, support_tier, date range, made_sla. The API accepts explicit filters, and there is an optional **LLM/regex self-query parser** ("P1 database issues in production last month" → filters) |
| 2.4 | **Score threshold / OOD detection**: if the top rerank score is below τ (tuned on eval, out-of-scope queries), return `no_confident_match` instead of hallucinating |
| 2.5 | `ResolutionService`: builds the context, calls the LLM (with fallback), parses JSON, attaches citations |
| 2.6 | **API** (FastAPI, versioned `/api/v1`, `X-API-Key` auth, rate limit via `slowapi`): |

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health`, `/ready` | Liveness; readiness (index loaded, LLM status) |
| POST | `/api/v1/search` | Query + filters + top_k → ranked incidents with score breakdown |
| POST | `/api/v1/resolve` | Query → retrieved incidents + grounded resolution + validation + fix accuracy |
| POST | `/api/v1/triage` | New ticket text → category, priority, group, tier, SLA risk, ETA (P50/P90) |
| POST | `/api/v1/agents/run` | Full multi-agent L1→L3 workflow; returns the handoff packet and trace |
| POST | `/api/v1/rca` | Root-cause hypotheses with evidence |
| POST | `/api/v1/feedback` | Rating, "fix worked?", correct incident ID, comment |
| GET | `/api/v1/incidents/{id}`, `/api/v1/stats` | Detail; KB and feedback analytics |
| GET | `/.well-known/agent.json`, `/a2a/*` | A2A agent cards and JSON-RPC task endpoint |
| GET | `/metrics` | Prometheus |
| POST | `/admin/reindex` | Rebuild indexes |

Streaming (`/resolve?stream=true`, SSE) is a stretch goal for a nicer UI.

### Task 3 — Triage and advanced incident intelligence (25%)
| Capability | Implementation | Metric |
|---|---|---|
| **Classification** | TF-IDF (word + char n-grams) + LogisticRegression, calibrated (`CalibratedClassifierCV`) for `category` and `assignment_group`. Blended with a **kNN vote** of the top-10 retrieved neighbours. If confidence < 0.55, fall back to LLM zero-shot with the label list | Macro-F1, confusion matrix |
| **Priority** | Predict impact and urgency from text (keywords like "all users", "production", "live broadcast", "revenue") → ITIL matrix → priority. Explainable, and no leakage (the reference notebook's 98% accuracy is leakage) | Accuracy, P1/P2 recall (most important) |
| **Routing** | Group from the classifier. Tier rules: P1 → min L2, security → SOC, low confidence → L1 triage queue | Routing accuracy |
| **Escalation** | Rule engine plus predicted SLA-breach risk: escalate if P1/P2, SLA risk > 0.6, fix accuracy < 0.5, or the validator flags it | Escalation precision/recall |
| **Reranking** | Cross-encoder on the top 30, plus a **feedback boost** (Bayesian: (up+1)/(up+down+2) per incident, weight 0.1) | nDCG@10 lift vs no rerank |
| **Resolution-time prediction** | LightGBM/GBR **quantile regression** (α = 0.5, 0.9) on log(hours). Features known **at open time only**: category, priority, tier, env, region, ci_type, contact_type, hour/weekday, text-embedding PCA(16). Excludes reassignment/reopen (leakage) | MAE (hours), pinball loss, P90 coverage |
| **SLA-breach risk** | Calibrated classifier on the same features → probability | ROC-AUC, Brier |
| **Fix-accuracy assessment** | Score per suggested fix: 0.35 × rerank similarity + 0.25 × historical success of that root cause (1 − reopen rate, made_sla rate) + 0.2 × consensus (share of top-k incidents with the same root cause) + 0.2 × validator verdict, then updated with user "fix worked?" feedback | Correlation with ground truth (correct pattern/root cause) |
| **LLM-based validation** | Validator agent (a different or cheaper model) checks that (a) each step is supported by a cited incident, (b) there are no dangerous commands without warnings (e.g. `DROP`, `rm -rf`, disabling security), (c) the answer addresses the query. Returns `{grounded, unsupported_claims[], safety_flags[], verdict}`. Also a rule-based citation check (cited IDs ⊆ retrieved IDs) | Faithfulness, hallucination rate |
| **L1–L3 handoff** | L1 agent: KB fix with steps plus the user-safe workaround. If unresolved or low confidence → **handoff packet** (JSON: ticket summary, triage, steps tried, evidence, hypotheses, SLA clock) to L2. L2 runs deeper diagnostics and RCA. L3 (engineering) gets RCA and a "problem record" draft (ITIL problem management) | Demo trace |
| **A2A communication** | Each agent (Triage, Retrieval/Resolver, Validator, RCA, Escalation) exposes an **Agent Card** (name, skills, input/output schema) and communicates through A2A-style JSON-RPC `tasks/send` messages (`task_id, from_agent, to_agent, parts, artifacts, status`). In-process bus by default, HTTP endpoints `/a2a/{agent}` to show interoperability. The full message trace is stored and shown in the UI | Trace view |
| **Root-cause analysis** | (1) Statistical: distribution of `root_cause_id` among the top-20 similar incidents ("62% → unindexed query, 25% → stale stats"). (2) LLM 5-Whys over that evidence with a confidence per hypothesis. (3) Diagnostic checks to confirm each hypothesis | RCA top-1/top-2 accuracy vs `root_cause_id` |

### Task 4 — Evaluation, feedback and user application (20%)
**Evaluation harness** (`app/evaluation/run_eval.py` → `reports/eval_report.md` + JSON):
| Layer | Metrics | Data |
|---|---|---|
| Retrieval | Hit@1/3/5, Recall@10, **MRR**, **nDCG@10** (relevance: same root cause = 2, same pattern = 1) | 58 in-scope queries (50 paraphrase + 8 keyword) |
| OOD / safety | Correct refusal rate on 6 out-of-scope queries (incl. prompt injection) | `query_type=out_of_scope` |
| Generation | **Faithfulness / groundedness** (LLM-judge + citation check), answer relevancy, context precision (RAGAS-style), step overlap with ground-truth steps (ROUGE-L / embedding similarity) | Same queries |
| Triage | Accuracy and macro-F1 for category/group, P1/P2 recall | Stratified 80/20 split (and 5-fold CV) |
| Prediction | MAE, pinball loss, P90 coverage; SLA AUC | Time-based split (train on older, test on newest 20%, which is realistic) |
| System | p50/p95 latency per stage, LLM cost per query, fallback rate | Load test with `locust` (optional) |

**Ablation table** (the slide that impresses panels):
| Config | Hit@5 | MRR | nDCG@10 |
|---|---|---|---|
| BM25 only | … | … | … |
| Dense only | … | … | … |
| Hybrid (RRF) | … | … | … |
| Hybrid + rerank | … | … | … |
| Hybrid + rerank + feedback boost | … | … | … |

**Feedback loop:** the UI offers 👍/👎 per result and per answer, "Did this fix work?" (Yes/Partly/No), "Correct incident was…", and a free-text comment. These are stored in SQLite (`feedback` table with query, results, model, prompt version, timestamps) and used for:
1. Online reranking boost.
2. **Knowledge-gap detection**: low-confidence or thumbs-down queries are clustered, and the LLM drafts a new KB article for human approval.
3. Weekly retraining of the triage classifier with corrected labels.
4. Regression tests: every 👎 query with a corrected answer joins the eval set (golden set grows).

**Front-end (Streamlit, multi-page):**
1. **Ask / Resolve**: query box, filter sidebar, answer card (steps with citation chips, confidence, fix-accuracy bar, model used and fallback level), similar incidents with "why matched", feedback buttons.
2. **Triage a new ticket**: predicted category/priority/group/tier, SLA risk gauge, ETA P50/P90.
3. **Agent workflow**: live L1→L2→L3 timeline and A2A message trace, handoff packet download (JSON/Markdown).
4. **Insights dashboard**: incidents by category/priority, SLA met by priority, top root causes, **emerging-incident detector** (spike of similar tickets).
5. **Evaluation**: latest eval report and ablation charts.
6. **Feedback admin**: ratings, knowledge gaps, drafted KB articles.

### Task 5 — Architecture, documentation and demonstration (10%)
- `docs/architecture.pdf` + `.jpeg` (§3.1), `docs/design.md` (decisions and trade-offs from §3.2, §4, §5 and the alternatives rejected), `docs/data_preparation.md`, `docs/evaluation.md`, `docs/api.md` (plus auto `/docs`), `README.md`.
- 10-minute panel plan in §9.

---

## 6. Innovations beyond the brief (AI-engineer level)
Priority P1 = do it, P2 = if time permits.
| # | Innovation | Why a panel cares | Pri |
|---|---|---|---|
| 1 | **Graceful-degradation LLM layer** (cache → OpenRouter multi-model → app chain → extractive) with a circuit breaker and cost telemetry | Production reliability thinking | P1 ✅ |
| 2 | **Leakage-aware ML** (open-time features only) and calling out the 98% leakage in the reference notebook | Shows ML maturity | P1 ✅ |
| 3 | **Confidence-gated answers + OOD refusal + prompt-injection guard** | Safety, no hallucinated fixes | P1 ✅ |
| 4 | **Explainable retrieval** (BM25 matched terms, dense score, rerank score per result) | Trust | P1 ✅ |
| 5 | **Fix-accuracy score learned from outcomes** (reopen/SLA history plus feedback) | Closes the loop | P1 ✅ |
| 6 | **Emerging / major-incident detection**: when ≥ N new tickets in 1 h are within cosine 0.85 of each other, raise "possible major incident" and link them | Real SRE value | P1 ✅ |
| 7 | **Duplicate-ticket detection** at triage time (existing open ticket similarity > 0.9) | Reduces noise | P2 (open) |
| 8 | **Knowledge-gap mining + LLM-drafted KB articles** with human approval | Continuous improvement | P2 ✅ |
| 9 | **Self-query filter extraction** ("P1 network issues in Mumbai last week" → filters) | Better UX | P2 ✅ |
| 10 | **MCP server** (`mcp_server.py`) exposing `search_incidents`, `resolve`, `triage` as tools, so Claude Desktop/Cursor/Copilot can use the KB | Modern agentic integration | P2 (open) |
| 11 | **Handoff packet → ITIL Problem record** auto-draft for recurring root causes | ITIL alignment (incident → problem mgmt) | P2 ✅ |
| 12 | **Eval gate in CI** (fail if Hit@5 drops > 3 points) + prompt versioning | LLMOps | P1 ✅ |
| 13 | Observability: Prometheus metrics + optional **Langfuse** traces of every LLM call | Ops | P2 ✅ |
| 14 | Semantic **response cache** (embedding of query > 0.97 → reuse answer) | Cost and latency | P2 (open) |

---

## 7. Repository structure (target)
```
ai-powered-incident-knowledge-base-assistant/
├── PROJECT_PLAN.md            ← this file
├── README.md
├── .env.example  .gitignore  requirements.txt  pyproject.toml  Makefile
├── Dockerfile  docker-compose.yml  .github/workflows/ci.yml
├── data/
│   ├── raw/seed_incident_response_150.xlsx
│   └── processed/incident_kb_1000.{csv,xlsx}  eval_queries.csv  data_quality_report.json
├── scripts/  build_dataset.py  patterns.py  build_index.py  train_models.py
├── app/
│   ├── main.py                    # FastAPI factory, routers, middleware
│   ├── core/  config.py  logging.py  security.py  metrics.py
│   ├── schemas/  incident.py  search.py  resolve.py  triage.py  feedback.py  a2a.py
│   ├── ingestion/  loader.py  cleaner.py  pii.py  pipeline.py
│   ├── retrieval/  bm25.py  dense.py  hybrid.py  reranker.py  filters.py  ood.py
│   ├── llm/  openrouter_client.py  fallback.py  cache.py  prompts/*.md
│   ├── services/  resolution.py  triage.py  prediction.py  fix_accuracy.py  rca.py  validator.py  emerging.py
│   ├── agents/  base.py  a2a_bus.py  triage_agent.py  resolver_agent.py  validator_agent.py  rca_agent.py  escalation_agent.py  orchestrator.py
│   ├── feedback/  store.py  learning.py
│   ├── evaluation/  metrics.py  run_eval.py
│   └── api/v1/  search.py  resolve.py  triage.py  agents.py  feedback.py  admin.py  a2a.py
├── ui/  streamlit_app.py  pages/1_Resolve.py …
├── storage/  (chroma/, bm25.pkl, models/, feedback.db)  — git-ignored
├── notebooks/  01_eda.ipynb  02_eval_analysis.ipynb
├── reports/  eval_report.md  figures/
├── docs/  architecture.pdf/.jpeg  design.md  data_preparation.md  evaluation.md  api.md  demo_script.md
└── tests/  test_ingestion.py  test_retrieval.py  test_llm_fallback.py  test_api.py  test_agents.py  test_eval_gate.py
```

---

## 8. Build schedule (≈ 12 working days, adjust to your deadline)
| Day | Milestone | Done when |
|---|---|---|
| 0 | Dataset + plan + README | ✅ **Done** |
| 1 | Repo skeleton, config/.env, logging, FastAPI health, Makefile, Docker | `GET /health` returns 200 ✅ |
| 2 | Ingestion pipeline + BM25 + Chroma indexing | `make index` builds storage ✅ |
| 3 | Hybrid retrieval + RRF + filters + reranker + `/search` | Brief sample queries return the right pattern in the top 3 ✅ |
| 4 | OpenRouter client + fallback chain + cache + `/resolve` with citations | Mocked failure tests pass; offline mode works ✅ |
| 5 | Eval harness v1 + ablation | `reports/eval_report.md` generated ✅ |
| 6 | Triage classifier + priority + routing + `/triage` | Macro-F1 reported ✅ |
| 7 | Resolution-time/SLA models + fix-accuracy + validator | Metrics in report ✅ |
| 8 | Agents + A2A bus + L1–L3 handoff + RCA + `/agents/run` | Trace JSON produced ✅ |
| 9 | Streamlit UI (all pages) + feedback store + boost | End-to-end demo works in the UI ✅ |
| 10 | Innovations P1 (emerging-incident, OOD guard, CI eval gate), tests ≥ 70% core coverage | CI green ✅ |
| 11 | Docs: architecture PDF/JPEG, design.md, README polish, screenshots | Fresh-clone setup works in < 10 min ✅ |
| 12 | Rehearse the demo twice, record a backup video | Demo < 8 min |

---

## 9. Panel presentation (10 minutes)
**Demo (8 min)**
1. (0:45) Problem and impact: MTTR, 37% SLA miss, reassignments. One architecture slide.
2. (1:00) Data story: "given 150 rows, but only 7 unique and 128 mislabelled" → how we built a calibrated 1,000-row KB. Show `data_quality_report.json`.
3. (2:00) Live: type brief question #2 (records freezing) → hybrid results with "why matched", grounded answer with citations, fix-accuracy, model used. Apply a filter (Production, P1).
4. (1:30) Live: triage a new ticket → category, priority, group, SLA risk, ETA → run agents → L1 fails → handoff packet to L2 → RCA hypotheses. Show the A2A trace.
5. (0:45) Resilience: set an invalid model / disconnect → watch the fallback levels in `llm_meta`, then the extractive answer.
6. (1:15) Evaluation: ablation table (hybrid + rerank wins), faithfulness, triage F1, OOD refusal. Feedback loop and knowledge-gap view.
7. (0:45) Design trade-offs and what we'd do in production (pgvector, Kafka ingestion from ServiceNow, SSO).

**Q&A prep (2 min)** — likely questions:
- *Why hybrid and not just vectors?* Error codes and CI names need exact match; the ablation proves the gain.
- *Isn't synthetic data cheating?* It's calibrated on 46k real tickets; the seed was 95% duplicates; eval queries are hand-written; the pipeline is source-agnostic (swap in a ServiceNow export).
- *How do you stop hallucination?* Grounded prompt, citation check, validator agent, confidence threshold, extractive fallback.
- *What if OpenRouter is down?* The 4-level fallback; the service never 500s due to the LLM.
- *How does it improve over time?* Feedback boost, golden-set growth, retraining, knowledge-gap drafting.
- *Why not fine-tune an LLM?* 1k rows; RAG is cheaper, updatable without retraining, and cites sources.

---

## 10. Risks and mitigations
| Risk | Mitigation |
|---|---|
| OpenRouter free models rate-limited or renamed | Model names in `.env`, a paid cheap primary, the fallback chain, cache, and the offline extractive mode |
| Model downloads (HF) slow or blocked on the office network | `make download-models` caches to `storage/models`; `HF_HUB_OFFLINE=1`; MiniLM fallback |
| Synthetic data too "easy" | Hand-written eval queries, 3 description voices, a hard-negative check (confusable pairs, e.g. DB-01 vs DB-02), optional LLM paraphrase pass |
| Windows/Python version issues | Python 3.10–3.12, Docker path, pinned requirements |
| Demo-day failure | Recorded backup video, offline mode, pre-built indexes committed as a release artifact |

## 11. Definition of done (checklist)
- [x] Clean 1,000-row KB + data dictionary + quality report + eval queries
- [x] API on :8000, UI on :8501 (local run verified); Dockerfile + docker-compose provided (not yet built on this machine)
- [x] `/search`, `/resolve`, `/triage`, `/agents/run`, `/rca`, `/feedback`, A2A documented in OpenAPI + docs/api.md
- [x] OpenRouter key via `.env` only; fallback proven by tests (fake transport); offline mode works
- [x] All T3 capabilities implemented and visible in the UI trace
- [x] `reports/eval_report.md` with metrics + ablation; CI eval gate (Hit@5 ≥ 0.93)
- [x] Architecture PDF + JPEG + PNG, design.md, README with sample query/response
- [x] Next.js 16 web UI (replica of the Streamlit UI) on :3100
- [x] Enterprise layer: sign-in, roles (engineer L1/L2/L3 + admin), tier queues, one-tier escalation with handoff packets / problem records, KB governance (propose → curator agent → admin approve → hot re-index), audit log, user management
- [x] MCP server, knowledge-curator agent, query expansion, ETL pipeline with data-quality gates + SQLite warehouse, training run registry + model card, Linux/PowerShell scripts, free-model benchmark (docs/model_selection.md)
- [x] RUN_GUIDE.md (setup, roles, demo walkthrough, troubleshooting)
- [ ] Live OpenRouter run with your key (LLM mode + `--judge` eval)
- [ ] Demo rehearsed ≤ 8 min, backup video recorded
