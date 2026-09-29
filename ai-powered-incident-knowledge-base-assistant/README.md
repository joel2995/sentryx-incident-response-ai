# AI-Powered Incident Knowledge Base Assistant

An IT-support engineer describes an incident in plain English. The assistant does the following:
- Finds the most similar past incidents with **hybrid search**: BM25 + dense vectors → Reciprocal Rank Fusion → cross-encoder rerank, with metadata filters.
- Returns a **grounded, cited fix**. It is written by a free **OpenRouter** LLM, and when no LLM is available a **trained ML answer selector** chooses the documented fix instead.
- **Triages** the ticket: category, ITIL priority, team, SLA risk and time to fix.
- Moves tickets **L1 → L2 → L3** with handoff packets, agent-built root-cause analysis and problem records.
- Lets a **Copilot chat assistant** answer questions about tickets, SLAs, fixes and how to use the app.
- **Learns from feedback** and from **admin-approved knowledge**.

> Prodapt capstone, Project 1.
> - Architecture and design: [Architecture_and_Design.pdf](Architecture_and_Design.pdf), with details in [docs/design.md](docs/design.md).
> - Tester walkthrough: [docs/Tester_Walkthrough.pdf](docs/Tester_Walkthrough.pdf).

![Architecture](docs/architecture.png)

## Results at a glance
From [reports/eval_report.md](reports/eval_report.md): 58 hand-written in-scope queries + 6 out-of-scope, CPU laptop. `python -m app.evaluation.run_eval --gate` checks **10 quality gates**, all passing, and CI fails if any gate regresses.

| Retrieval config | Hit@1 | Hit@5 | MRR@10 | nDCG@10 | p95 latency |
|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.948 | 0.914 | 0.862 | 4 ms |
| Dense only | 0.845 | 0.931 | 0.880 | 0.814 | 30 ms |
| Hybrid (RRF) | 0.897 | 0.931 | 0.914 | 0.869 | 32 ms |
| Hybrid + rerank | 0.948 | 0.983 | 0.960 | 0.920 | 426 ms |
| **Hybrid + rerank + expansion (production)** | **0.966** | **1.000** | **0.980** | **0.944** | 422 ms |

- **Out-of-scope and prompt-injection queries:** 100% refused, with 0% false refusals.
- **Answers:** 100% grounded, with 100% citation coverage and 0 invalid citations. The root cause is correct 96.6% of the time.
- **ML fallback:** with no LLM available, the served fix comes from the correct failure pattern for 98.3% of unseen questions (the old hand-written rule: 89.7%).
- **Triage on unseen queries:** category 91.4%, team 87.9%.
- **Copilot:** 96.7% intent accuracy on held-out phrasings.
- **Warehouse analytics** over 46,606 real tickets run in about 4 s. Covering indexes make the dashboard queries 13× faster.

---

## Features
| Area | What is implemented |
|---|---|
| Knowledge base | 1,000 cleaned and enriched incidents: 50 failure patterns, 101 root causes, 10 categories. Pydantic validation, secret/PII masking, incremental re-indexing, admin-approved additions |
| Retrieval | BM25 (keeps error codes) ∥ `bge-small-en-v1.5` in ChromaDB → RRF → `ms-marco-MiniLM` cross-encoder → feedback boost → diversity cap. Self-query filters ("P1 database issues in production last 3 months"), query expansion, calibrated out-of-scope refusal, explainable scores |
| Answer + fallback | **L0** cache → **L1** OpenRouter routing across free models → **L2** app-side model chain + circuit breaker + 75 s budget → **L3 ML answer selector** (gradient boosting over retrieval evidence and fix history: picks the documented fix, never generates text). `scripts/check_llm.py` and the Admin → System button test the chain live |
| Triage & prediction | TF-IDF + LR ⊕ kNN (LLM zero-shot only when unsure), ITIL impact × urgency, routing, P50/P90 time to fix (quantile GBM), SLA-breach risk. Leakage-free, time-based splits |
| Quality & guardrails | Fix-accuracy score; citation and unsafe-action validation, optional LLM judge; layered guardrails (input, KB context, egress to the LLM, output review, storage masking) |
| Tickets & escalation | Tickets enter at L1 (P1/security at L2), duplicate detection, one-tier escalation to the least-busy engineer with a handoff packet, RCA at L2, ITIL problem record at L3 |
| Agents | 9 agents exchanging A2A (JSON-RPC `tasks/send`) messages, orchestrated by a **LangGraph** `StateGraph` (conditional handoff edges, checkpoints); **LangChain** retriever + tools; **MCP server** (6 tools) |
| Copilot chat | Floating assistant on every page for engineers and admins. **ML intent classifier** → **LangGraph** dialogue with memory → live tools: incident fixes, ticket status, my queue, SLA risk, proposals, KB stats; for admins also system health, Kafka alerts and quality. Role-scoped and guarded |
| Knowledge governance | Engineers propose → curator agent checks duplicates, completeness, PII, secrets and planted instructions → admin approves / edits / rejects → searchable in seconds |
| Evaluation | Retrieval ablation, refusal sweep, triage, answer quality, ML fallback vs rule, Copilot NLU, 10-gate scorecard (CI), LangSmith experiments |
| Streaming (Kafka) | The API produces domain events (tickets, knowledge, queries, feedback, guardrails, audit, logs); consumer groups load the warehouse and raise **major-incident** and **SLA at-risk / breached** alerts; replay producer for real history. Works without a broker on an equivalent local event log |
| Data & analytics | pandas ETL with 8 data-quality gates → SQLite warehouse → **optimised SQL analytics** (fact table, covering indexes, window functions, `EXPLAIN QUERY PLAN`) + a scikit-learn long-running-ticket model |
| Observability | **LangSmith** traces (retrieval, triage, each LLM call, LangGraph), feedback on traces; JSON logs with request ids, Prometheus `/metrics`, audit log |
| UI | **Next.js 16 + React 19 + Tailwind v4**: role-aware pages for engineers and admins, light/dark mode, charts, command palette (Ctrl + K), Copilot |
| Ops | JWT roles + service API key, rate limit, login throttle, Docker Compose (API, web, Kafka, consumer) with non-root images and health checks, GitHub Actions CI |

## Quick start
Full instructions: [RUN_GUIDE.md](RUN_GUIDE.md). Functional test checklist: [TESTING_GUIDE.md](TESTING_GUIDE.md).

```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # one-time: venv, deps, .env, ETL, index, models, npm
powershell -ExecutionPolicy Bypass -File scripts\start.ps1     # API :8000 + web :3100
bash scripts/smoke_test.sh                                      # end-to-end check (Git Bash / Linux)
python scripts/check_llm.py                                     # is the LLM answering right now?
```
On Linux or macOS, use `bash scripts/setup.sh`, `bash scripts/start.sh` and `bash scripts/stop.sh`.

Sign in at **http://localhost:3100**:
- `admin` (knowledge-base admin);
- `l1.engineer` / `l2.engineer` / `l3.engineer` (IT-support engineers, one per tier).

Passwords come from `.env`; the defaults are in `.env.example`.

## How the training topics map to this project
| Training module | Where it is |
|---|---|
| **Linux** | Bash/PowerShell setup, start, stop and smoke-test scripts (process management, PID files, health polling); Makefile; Dockerfiles on Debian-slim / Alpine running as **non-root** with `HEALTHCHECK`s |
| **Python full stack** | FastAPI microservice (REST, Pydantic contracts, JWT + RBAC, rate limiting, OpenAPI), SQLite (WAL, indexed) + ChromaDB, **Next.js 16 + TypeScript** frontend with a server-side proxy, pytest, ruff, GitHub Actions |
| **Gen AI** | Hybrid RAG with reranking and calibrated refusal; grounded, cited answers via OpenRouter with a 4-level fallback; JSON repair + quality gate; LLM-as-judge; layered guardrails; **LangGraph** multi-agent workflow over A2A; **LangChain** retriever/tools; **LangSmith** tracing/feedback/evaluation; **MCP** server; Copilot dialogue graph |
| **Machine learning** | Triage classifiers, quantile GBM resolution time, SLA-risk model, the **ML answer selector** (fallback level 3), the **Copilot intent classifier** and the long-running-ticket model on real data; model selection by (grouped) cross-validation, leakage checks, model card and run registry |
| **Data engineering** | ETL on 46,606 real ServiceNow tickets (profiling, cleaning, 8 quality gates, SQLite warehouse, calibration); optimised SQL analytics (fact table, covering indexes, window functions, query plans); **Kafka** producers/consumers with at-least-once delivery and an idempotent sink |

## Sample usage
```bash
curl -X POST http://localhost:8000/api/v1/resolve -H "Content-Type: application/json" -H "X-API-Key: dev-key" \
     -d "{\"query\": \"Users report the application freezes when they update records\", \"top_k\": 5}"
```
The response contains:
- `results`: ranked incidents with a score breakdown and the matched terms;
- `resolution`: summary, steps with `INC-…` citations, likely root causes and a workaround;
- `validation`: grounded flag, citation coverage and safety flags;
- `fix_accuracy`, `triage` and `guardrails`;
- `llm_meta`: the model used and the **fallback level**, where 1-2 means an LLM answered and 3 means the ML selector did.

The full list of endpoints is in [docs/api.md](docs/api.md), and interactive docs are at http://localhost:8000/docs.

## Dataset
| File | Description |
|---|---|
| `data/raw/seed_incident_response_150.xlsx` | Provided file (150 rows: only 7 unique incidents, 85 mislabelled) |
| `data/raw/external/ITSM_data.csv` | 46,606 real ServiceNow tickets (calibration + warehouse analytics) |
| `data/processed/incident_kb_1000.csv` / `.xlsx` | Knowledge base: 1,000 × 42. The workbook adds a data dictionary, pattern catalogue and eval queries |
| `data/processed/eval_queries.csv` | 64 labelled, hand-written evaluation queries |

Details: [docs/data_preparation.md](docs/data_preparation.md).

## Project structure
```
app/
  api/            REST v1, workspace (auth, tickets, KB, admin), Copilot, A2A routers
  assistant/      Copilot: intent classifier (ML), in-app guide, LangGraph dialogue + tools
  agents/         A2A protocol, 9 agents, LangGraph L1->L3 graph, native orchestrator
  core/           config, logging, security, guardrails, metrics
  engine.py       composition root (loads indexes + models once)
  evaluation/     evaluation harness + scorecard, LangSmith experiments
  events/         event bus (Kafka producer / local event log), log shipping
  feedback/       query log, ratings, fix outcomes, knowledge gaps (SQLite)
  ingestion/      load -> validate -> clean -> mask -> documents
  integrations/   LangChain retriever + tools
  llm/            OpenRouter client (cache, routing, chain, breaker, health check), prompts
  observability/  LangSmith tracing + feedback
  retrieval/      BM25, embeddings, ChromaDB, filters, expansion, reranker, hybrid search, index build
  services/       resolution, ML answer selector, triage, ML models, quality, RCA
  streaming/      consumer groups (warehouse sink, major-incident detector, SLA monitor), replay producer
  workspace/      users, JWT, tickets + escalation, KB governance, audit (SQLite)
web/              Next.js app: pages, API proxy, components (Copilot, charts, command palette)
pipelines/        itsm_etl (ETL -> warehouse), analytics (optimised SQL + scikit-learn)
mcp_server/       MCP server (6 tools over JSON-RPC stdio)
scripts/          dataset, index, training, LLM check, diagrams/PDFs, setup/start/stop/smoke test
tests/            unit + integration tests (fake LLM transport, eval gate)
docs/             architecture, design, AI components, streaming & analytics, API, evaluation, data, models, PDFs
reports/          eval_report.md / eval_results.json, analytics_report.md, data_quality_itsm.md
notebooks/        01_eda.ipynb
```

## Configuration (`.env`)
| Variable | Default | Meaning |
|---|---|---|
| `OPENROUTER_API_KEY` | – | Empty = no LLM; answers come from the ML fallback |
| `LLM_PRIMARY_MODEL` / `LLM_FALLBACK_MODELS` | `nvidia/nemotron-3-super-120b-a12b:free` / `qwen…,gemma…,…,openrouter/free` | Free models, in fallback order |
| `LLM_VALIDATOR_MODEL` | `google/gemma-4-26b-a4b-it:free` | Independent judge model |
| `LLM_TIMEOUT_S` / `LLM_TOTAL_BUDGET_S` | `45` / `75` | Per call / whole chain; after the budget the ML fallback answers |
| `LLM_MODE` | `auto` | `offline` forces the ML fallback |
| `EMBEDDING_MODEL` / `RERANKER_MODEL` | bge-small-en-v1.5 / ms-marco-MiniLM-L-6-v2 | Local models |
| `OOD_THRESHOLD` | `0.40` | Minimum confidence to answer (tuned in the eval sweep) |
| `AGENT_ENGINE` | `langgraph` | `langgraph` or `native` (same decisions) |
| `EVENT_BUS` / `KAFKA_BOOTSTRAP_SERVERS` | `file` / `localhost:9092` | `kafka`, `file` (local event log) or `off` |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | `false` / – | LangSmith tracing (inputs masked) |
| `SERVICE_API_KEY` | `dev-key` | Machine-to-machine key (MCP, scripts, CI). **Change outside local dev** |
| `DEMO_ADMIN_PASSWORD` / `DEMO_ENGINEER_PASSWORD` | see `.env.example` | Demo accounts seeded on first start |

## Tech stack
Python · FastAPI · Pydantic v2 · ChromaDB · rank_bm25 · sentence-transformers · scikit-learn · OpenRouter (OpenAI SDK) · LangGraph · LangChain · LangSmith · MCP · Apache Kafka (kafka-python) · SQLite · Prometheus · Next.js 16 · React 19 · Tailwind v4 · Docker · pytest · ruff · GitHub Actions

## Limitations and next steps
- 850 of the 1,000 incidents are synthetic (calibrated on real data). A real ServiceNow export with resolution notes can be dropped in, followed by rerunning `build_index` / `train_models`.
- Free OpenRouter models are rate-limited: about 50 requests/day without credits, and 1,000/day after a one-time $10 top-up. When the quota is used up, answers come from the ML fallback. `scripts/check_llm.py` explains the situation.
- Priority from text reaches ~48% exact accuracy; it is tuned for P1/P2 recall and backed by explicit high-impact rules.
- The cache, rate limiter and Copilot memory are in-process. Use Redis and Postgres for multiple replicas.

## Acknowledgements
- Brief and seed data: Prodapt training programme.
- Calibration data: [ITSM-Incident-Management](https://github.com/AkshayDusad/ITSM-Incident-Management) and [ML-Incident-Management](https://github.com/san-git/ML-Incident-Management).
