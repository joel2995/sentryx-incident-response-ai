# AI-Powered Incident Knowledge Base Assistant

A support engineer describes an incident in plain English. The assistant does the following:
- Finds the most similar past incidents with **hybrid search**: BM25 + dense vectors → Reciprocal Rank Fusion → cross-encoder rerank, with metadata filters.
- Returns a **grounded, cited resolution** from an LLM on **OpenRouter**, falling back automatically down a four-level chain.
- **Triages** the ticket: category, ITIL priority, routing, SLA-breach risk and ETA.
- Runs an **L1 → L2 → L3 multi-agent workflow over A2A**, including root-cause analysis.
- **Learns from feedback.**

> Prodapt capstone, Project 1.
> - Plan: [PROJECT_PLAN.md](PROJECT_PLAN.md)
> - Design and trade-offs: [docs/design.md](docs/design.md)
> - Architecture: [docs/architecture.pdf](docs/architecture.pdf) / [.jpeg](docs/architecture.jpeg)

![Architecture](docs/architecture.png)

## Results at a glance
From [reports/eval_report.md](reports/eval_report.md): 58 hand-written in-scope queries + 6 out-of-scope, on a CPU laptop.

| Retrieval config | Hit@1 | Hit@5 | MRR@10 | nDCG@10 | p95 latency |
|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.948 | 0.917 | 0.866 | 4 ms |
| Dense only | 0.845 | 0.931 | 0.880 | 0.816 | 27 ms |
| Hybrid (RRF) | 0.897 | 0.931 | 0.914 | 0.873 | 29 ms |
| **Hybrid + rerank (production)** | **0.948** | **0.983** | **0.959** | **0.920** | 433 ms |

- **All 4 sample questions from the brief** rank the correct incident type first.
- **Out-of-scope / prompt-injection queries:** 100% refused, with 0% false refusals.
- **Triage on unseen queries:** category 91%, assignment group 86%.
- **Resolutions:** 100% of steps cite a retrieved incident; 0 invalid citations.
- **Tests:** 35 pass, including an evaluation gate on Hit@5.

---

## Features
| Area | What is implemented |
|---|---|
| Knowledge base | 1,000 cleaned and enriched incidents: 50 failure patterns, 101 root causes, 10 categories. Pydantic validation, PII redaction, incremental re-indexing |
| Retrieval | BM25 (keeps error codes) ∥ `bge-small-en-v1.5` in ChromaDB → RRF → `ms-marco-MiniLM` cross-encoder → feedback boost → diversity cap. Explainable scores |
| Filters | category, subcategory, priority, environment, region, CI type, tier, group, SLA outcome, date range. Also extracted automatically from text ("P1 database issues in production last month") |
| Resolution | OpenRouter LLM answers only from retrieved incidents, citing `INC-xxxx` per step, as JSON |
| Fallback | L0 cache → L1 OpenRouter `models[]` routing with retries → L2 app-side model chain + circuit breaker → L3 extractive answer (works with no key) |
| Triage | TF-IDF+LR blended with kNN votes (LLM zero-shot when unsure), ITIL impact×urgency priority, routing, escalation rules |
| Prediction | Resolution-time P50/P90 (quantile GBM, time-based split), SLA-breach risk. Open-time features only (no leakage) |
| Quality | Fix-accuracy score (similarity, historical success, consensus, validation, user outcomes); rule and LLM-judge validation (citations, unsupported claims, unsafe actions) |
| Agents | incident-commander, triage-, knowledge-, validator-, rca-, l1/l2/l3-agents. A2A Agent Cards and JSON-RPC `tasks/send`; handoff packet; full message trace |
| RCA | Root-cause distribution over similar incidents + 5-Whys (LLM or deterministic) + ITIL problem-record draft |
| Insights | KB analytics, emerging / major-incident cluster detection |
| Feedback | 👍/👎, correct-incident votes, "did the fix work?", knowledge-gap mining, LLM-drafted KB articles for review |
| UI | **Next.js 16 + Tailwind** web app (7 pages, light/dark, responsive, SVG charts with tooltips); the Streamlit UI is kept as an alternative |
| Guardrails | Input (normalise, length, prompt-injection, secret + PII masking) → context (planted instructions neutralised) → egress (nothing sensitive sent to OpenRouter) → output (masking, risky steps tagged REVIEW REQUIRED + forced escalation) → grounding (citations, calibrated refusal). See `docs/design.md` §13 |
| Ops | API key / JWT auth, rate limit, login throttle, JSON logs with request IDs, Prometheus `/metrics`, `/ready`, Docker, CI with lint + tests + eval |

---

## Quick start
**Full step-by-step instructions (setup, configuration, roles, demo walkthrough, troubleshooting): [RUN_GUIDE.md](RUN_GUIDE.md).**

```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # one-time: venv, deps, .env, ETL, index, models, npm
powershell -ExecutionPolicy Bypass -File scripts\start.ps1     # API :8000 + web :3100
bash scripts/smoke_test.sh                                      # end-to-end check (Git Bash / Linux)
```
Linux/macOS: `bash scripts/setup.sh`, `bash scripts/start.sh`, `bash scripts/stop.sh`.

Sign in at **http://localhost:3100**:
- `admin` (knowledge-base admin);
- `l1.engineer` / `l2.engineer` / `l3.engineer` (IT-support engineers, one per tier).

Passwords are set in `.env`; the defaults are in `.env.example`.

## Users, escalation and knowledge ownership
- **Engineers** (tier L1, L2 or L3): ask, triage, work tickets, **escalate one tier at a time** and **propose** knowledge articles.
  - L1 → L2 carries an agent-built handoff packet and root-cause hypotheses.
  - L2 → L3 adds an ITIL problem record and change request.
  - Each step is reassigned to the least-busy engineer of the next tier.
- **Admins** own the knowledge base: **approve / edit / reject** proposals (pre-checked by the knowledge-curator agent) or write articles directly. Approved articles are indexed within seconds without restarting.
- Admins also manage users and tiers, and see evaluation, feedback, audit log and system health.

## How the training topics map to this project
| Training module | Where it is in the project |
|---|---|
| **Linux** | Bash scripts `scripts/setup.sh`, `start.sh`, `stop.sh`, `smoke_test.sh` (process management, `nohup`, PID files, health polling with `curl`); `Makefile`; Dockerfile on Debian-slim running as a **non-root user** with a `HEALTHCHECK`; logs in `storage/logs/` |
| **Python full stack** | FastAPI microservice (REST, Pydantic contracts, JWT auth, RBAC, rate limiting, OpenAPI docs), SQLite databases (WAL, indexed) + ChromaDB vector store, **Next.js 16 + TypeScript** frontend with a server-side proxy, Streamlit alternative UI, pytest (75 tests), ruff, GitHub Actions CI |
| **Gen AI** | RAG with hybrid retrieval (BM25 + bge embeddings + ChromaDB + RRF + cross-encoder rerank), grounded & cited LLM answers via **OpenRouter free models** with a 4-level fallback, JSON repair, LLM-as-judge validation, layered guardrails (injection, secret/PII masking, egress filter, risky-output review), **9 agents over A2A orchestrated with LangGraph** (state graph, conditional handoff edges, checkpointer), a **LangChain** retriever + tools adapter, a **knowledge-curator agent**, an **MCP server**, query expansion, calibrated out-of-scope refusal |
| **Data engineering (cleaning)** | `pipelines/itsm_etl.py`: extract → profile → clean 46,606 real ServiceNow tickets (mixed date formats, negative durations, corrupted fields, translations) → **8 data-quality gates** → load into a **SQLite warehouse** → calibration statistics; the dataset builder fixes the seed file (95% duplicates, shifted labels) with validation gates; PII redaction at ingestion |
| **Data engineering (training)** | `scripts/train_models.py`: TF-IDF + logistic regression triage, quantile gradient boosting for resolution time, SLA-risk classifier; **leakage-aware** features, time-based split, **run registry** (`storage/models/runs.jsonl`) and generated **model card** (`docs/model_card.md`); evaluation harness with ablation study |

## Sample usage

**Request**
```bash
curl -X POST http://localhost:8000/api/v1/resolve -H "Content-Type: application/json" -H "X-API-Key: dev-key" -d "{\"query\": \"Users are reporting that the application sometimes freezes when trying to open or update records. After a while it throws an error saying the request didn't complete.\", \"top_k\": 5}"
```

**Response** (real output in offline/extractive mode, abridged)
```json
{
  "in_scope": true,
  "triage": {"category": "Database", "priority": "P3", "assignment_group": "Database Administration (DBA)",
             "support_tier": "L3", "sla_breach_risk": 0.552, "eta_hours": {"p50": 23.7, "p90": 62.2}},
  "results": [
    {"rank": 1, "incident_id": "INC-5774", "title": "Row Lock Contention / Deadlocks", "pattern_id": "DB-02",
     "scores": {"bm25_rank": 3, "dense_rank": 1, "dense_similarity": 0.73, "rerank": 7.06, "final": 0.97,
                "matched_terms": ["application", "complete", "error", "freez", "record", "request"]}}
  ],
  "resolution": {
    "summary": "2 similar past incident(s) (INC-5774, INC-5648) were caused by: Long-running transaction holds row locks ...",
    "likely_root_causes": [
      {"root_cause": "Long-running transaction holds row locks while waiting on user/external calls", "share_of_similar": 0.40},
      {"root_cause": "Two code paths update the same tables in opposite order causing deadlocks", "share_of_similar": 0.40}],
    "steps": [
      {"action": "Identify blocking sessions (pg_locks / sys.dm_tran_locks / v$session)", "citations": ["INC-5774", "INC-5648"]},
      {"action": "Kill the blocking session after impact check", "citations": ["INC-5774", "INC-5648"]},
      {"action": "Shorten transaction scope in the code", "citations": ["INC-5774", "INC-5648"]},
      {"action": "Add lock timeout and retry logic", "citations": ["INC-5774", "INC-5648"]}],
    "workaround": "Kill the blocker session"
  },
  "validation": {"grounded": true, "citation_coverage": 1.0, "invalid_citations": [], "safety_flags": []},
  "fix_accuracy": {"score": 0.82, "label": "high",
                   "components": {"similarity": 0.97, "historical_success": 0.75, "consensus": 0.4, "validation": 1.0}},
  "llm_meta": {"mode": "extractive", "fallback_level": 3, "prompt_version": "resolve-v1.2"}
}
```
With an OpenRouter key the same call returns `"llm_meta": {"mode": "llm", "model_used": "openai/gpt-4o-mini", "fallback_level": 1, ...}`, and the LLM composes the steps. Citations are still checked against the retrieved incidents.

More endpoints (`/search`, `/triage`, `/agents/run`, `/rca`, `/feedback`, A2A) are listed in [docs/api.md](docs/api.md).

---

## Dataset
| File | Description |
|---|---|
| `data/raw/seed_incident_response_150.xlsx` | Provided file (150 rows) |
| `data/processed/incident_kb_1000.csv` / `.xlsx` | Knowledge base: 1,000 × 42. The workbook also has *Data Dictionary*, *Pattern Catalogue* and *Eval Queries* sheets |
| `data/processed/eval_queries.csv` | 64 labelled evaluation queries |
| `data/processed/data_quality_report.json` | Seed issues found and output distributions |

**Seed findings:**
- 143/150 rows are duplicates, leaving only 7 unique incidents.
- 128 rows were recategorised, 85 of them with clearly wrong labels.

**The 850 added rows** come from a 50-pattern failure catalogue. Their distributions are calibrated on 46,606 real ServiceNow tickets and the UCI incident event log.

Details: [docs/data_preparation.md](docs/data_preparation.md).

## Project structure
```
app/
  core/         config (pydantic-settings), JSON logging, security (auth, rate limit, PII, injection), metrics, TLS
  schemas/      API contracts
  ingestion/    load → validate → clean → PII redact → documents
  retrieval/    tokenizer, BM25, embeddings (+fallbacks), vector store (Chroma/NumPy), filters, reranker, hybrid, index build
  llm/          OpenRouter client (cache, retries, fallback chain, circuit breaker), versioned prompts
  services/     resolution, triage, ML models, quality (fix accuracy + validation), RCA + emerging incidents
  agents/       A2A protocol + specialist agents + L1-L3 orchestrator
  feedback/     SQLite store (query log, feedback, knowledge gaps, KB drafts)
  evaluation/   evaluation harness → reports/
  api/          REST v1 + A2A routers
  engine.py     composition root;  main.py  FastAPI app
web/            Next.js 16 app (App Router, TypeScript, Tailwind v4): pages, API proxy, components, charts
ui/             Streamlit app (alternative UI)
scripts/        build_dataset, patterns, build_index, train_models, make_architecture_diagram
tests/          unit + integration tests (fake LLM transport, TestClient, eval gate)
docs/           architecture (png/jpeg/pdf), design, data preparation, evaluation, API, demo script
notebooks/      01_eda.ipynb
reports/        eval_report.md, eval_results.json
```

## Configuration (`.env`)
| Variable | Default | Meaning |
|---|---|---|
| `OPENROUTER_API_KEY` | – | Empty → offline extractive mode |
| `LLM_PRIMARY_MODEL` | `openai/gpt-4o-mini` | Primary model |
| `LLM_FALLBACK_MODELS` | `google/gemini-2.0-flash-001,meta-llama/llama-3.3-70b-instruct:free` | Fallback chain, in order |
| `LLM_VALIDATOR_MODEL` | `google/gemini-2.0-flash-001` | Independent judge model |
| `LLM_TIMEOUT_S` / `LLM_MAX_RETRIES` | `20` / `2` | Per-call timeout and retries (429/5xx/timeouts only) |
| `LLM_MODE` | `auto` | `offline` forces extractive answers |
| `EMBEDDING_MODEL` / `RERANKER_MODEL` | bge-small-en-v1.5 / ms-marco-MiniLM-L-6-v2 | Local models |
| `VECTOR_BACKEND` | `chroma` | `chroma` or `numpy` |
| `OOD_THRESHOLD` | `0.40` | Minimum confidence to answer (tuned in the eval sweep) |
| `SERVICE_API_KEY` | `dev-key` | Required `X-API-Key` header value. **Change it outside local dev** |
| `RATE_LIMIT_PER_MINUTE` | `60` | Per key/IP |

## Tech stack
Python · FastAPI · Pydantic v2 · ChromaDB · rank_bm25 · sentence-transformers (bge-small, MiniLM cross-encoder) · scikit-learn · OpenRouter via the OpenAI SDK · SQLite · Prometheus client · Next.js 16 + React 19 + Tailwind v4 · LangGraph · LangChain · MCP · Streamlit + Plotly · Docker · pytest · ruff · GitHub Actions

## Limitations and next steps
- 850 of the 1,000 incidents are synthetic (calibrated). Swap in a real ServiceNow export with the same columns and rerun `build_index` / `train_models`.
- The priority model reaches ~50% accuracy because impact and urgency are only partly visible in ticket text. It is tuned for P1/P2 recall and backed by explicit high-impact rules.
- The rate limiter and cache are in-process. Use Redis for multi-replica deployments.
- An MCP server that exposes search/resolve as tools is planned (see PROJECT_PLAN.md §6).

## Acknowledgements
- Brief and seed data: Prodapt training programme.
- Calibration data: [ITSM-Incident-Management](https://github.com/AkshayDusad/ITSM-Incident-Management) and [ML-Incident-Management](https://github.com/san-git/ML-Incident-Management) (UCI *Incident management process enriched event log*).
