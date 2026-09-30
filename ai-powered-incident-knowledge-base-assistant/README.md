# ResolveX: AI-Powered Incident Knowledge Base Assistant

**Resolve recurring IT incidents in minutes, not hours.**

ResolveX is an enterprise incident-resolution platform for IT-support teams. An engineer describes an incident in plain English. ResolveX finds the most similar past incidents, gives a **step-by-step fix in which every step cites the incident it came from**, triages and routes the ticket, and escalates it **L1 → L2 → L3** with complete handoffs. Its chatbot, **Rex**, troubleshoots interactively: it asks the one or two questions that narrow down the cause and guides the fix one step at a time, and the same conversation follows the ticket from tier to tier. Every solved incident can become new, admin-approved knowledge.

> Prodapt capstone, Project 1: *AI-Powered Incident Knowledge Base Assistant*.
> **Set it up:** [SETUP.md](SETUP.md) · **Test every feature:** [TESTING_GUIDE.md](TESTING_GUIDE.md) ([PDF](docs/ResolveX_Testing_Guide.pdf)) · **Complete documentation (PDF):** [docs/ResolveX_Documentation.pdf](docs/ResolveX_Documentation.pdf)

![ResolveX architecture](docs/architecture.png)

---

## Contents
1. [The problem and the solution](#1-the-problem-and-the-solution)
2. [What each user can do](#2-what-each-user-can-do)
3. [Rex, the troubleshooting chatbot](#3-rex-the-troubleshooting-chatbot)
4. [How it works](#4-how-it-works)
5. [Results](#5-results)
6. [Brief requirements and what goes beyond them](#6-brief-requirements-and-what-goes-beyond-them)
7. [Technology](#7-technology)
8. [Quick start](#8-quick-start)
9. [Documentation](#9-documentation)
10. [Project structure](#10-project-structure)
11. [Configuration](#11-configuration)
12. [Data](#12-data)
13. [Quality: tests, evaluation, CI](#13-quality-tests-evaluation-ci)
14. [Limitations and roadmap](#14-limitations-and-roadmap)

---

## 1. The problem and the solution
IT-support teams solve the same incidents again and again: database lock-ups, expired certificates, VPN access, slow systems after a release. The fix is usually written down somewhere in an old ticket, but finding it takes long, first-line engineers escalate too early, and every escalation loses context ("what did you already try?").

| Problem | ResolveX's answer |
|---|---|
| Engineers describe symptoms vaguely, or paste exact error codes | **Hybrid search**: keyword (BM25, keeps `ORA-00060`, `x509`, `502`) + meaning (embeddings), fused and re-ranked |
| AI answers can be invented | **Grounded answers**: every step must cite a retrieved past incident; unknown problems are **refused**, not guessed |
| The AI service can be down or out of quota | **4-level fallback**: cache → **OpenAI gateway (gpt-4o-mini)** → OpenRouter model chain → a **trained ML answer selector** that serves the documented fix |
| Tickets land with the wrong team | **Triage**: category, ITIL priority, team, SLA target, breach risk and time-to-fix predicted on creation |
| Escalations lose context | **Handoff packets**, root-cause analysis at L2, ITIL problem records at L3, and **Rex conversations that travel with the ticket** |
| Knowledge goes stale | Solved tickets and Rex conversations become **proposals**, checked by a curator agent, **approved by an admin**, searchable in seconds |

## 2. What each user can do
| User | Main pages | What they get |
|---|---|---|
| **L1 engineer** (service desk) | Ask, Resolve, Tickets, Triage, Rex | Cited fixes in seconds, ticket auto-triage and duplicate warning, Rex guidance, one-click escalation with a handoff |
| **L2 engineer** (specialist) | L2 queue, ticket page, Rex | Handoff packet, root-cause hypotheses, Rex catch-up ("Picking up from L1") that continues from the next untried step |
| **L3 engineer** (expert) | L3 queue, ticket page, Rex | ITIL problem record, recurrence statistics, permanent fix; resolves and proposes knowledge |
| **Admin** (knowledge owner) | Overview, Knowledge base, Evaluation, Feedback, Users & roles, Audit log, System | Approval queue with curator review, articles from Rex conversations, knowledge gaps, quality scorecard, user tiers, audit trail, live health and LLM check |

Pages: *Ask · Resolve · Tickets · Triage · Escalate (L1 → L3) · Propose article · Insights* for everyone, plus *Overview · Knowledge base · Evaluation · Feedback · Users & roles · Audit log · System* for admins. Light/dark theme, command palette (Ctrl + K), and the Rex button on every page.

## 3. Rex, the troubleshooting chatbot
The pages already search, triage and escalate. Rex adds what they cannot: a **guided troubleshooting conversation**.

```
L1:  "Users say the app freezes when they save records"
Rex: Database · P4. Possible causes: long-running transaction holds row locks 52% · deadlocks from opposite lock order 47%
     To narrow it down: did it start right after a change?          [Yes] [No recent change] [Not sure]
L1:  Yes
Rex: Most likely cause: deadlocks (74%).  Step 1 of 4: Capture deadlock graph (INC-5603, INC-5533). Did it work?
L1:  didn't work      → Step 2 …      → Escalate  →  TCK-00042 escalated to L2 with everything tried
L2 opens the ticket:  "Picking up from L1" + steps tried + diagnostic checks → continues at Step 3
L3:  history + recurrence (7 past incidents, reopened 29%) → Draft problem record
Admin: "This incident was solved" → Propose KB article → approval queue
```

- **Diagnosis:** retrieval gives cause probabilities; Rex asks at most two questions, chosen by **expected information gain**, and updates the probabilities after each answer (Bayes).
- **Guidance:** the documented fix of the most likely cause, one cited step at a time; failed steps are remembered, and a cause whose steps all fail is ruled out.
- **Understanding:** buttons, or natural typing ("that fixed it", "skip this one", "escalate", "summary") via an ML intent classifier.
- **Workflow actions:** escalate (creates the ticket if needed), resolve, draft a problem record, propose a KB article, list knowledge gaps.
- **Safe and free:** guardrails on every turn, secrets and personal data masked before storage, no LLM needed. Results: **100% of simulated conversations resolved, right cause first 98.3%, 1.07 steps on average**.

## 4. How it works
1. **Data engineering (offline):** 46,606 real ServiceNow tickets are cleaned (8 data-quality gates) into a SQLite warehouse and used to calibrate a 1,000-incident knowledge base (the provided 150-row seed had only 7 unique incidents and 85 wrong labels).
2. **Indexing:** each incident is validated, masked, embedded (`bge-small-en-v1.5`) into ChromaDB and indexed with BM25.
3. **Query path:** guardrails (injection refusal, masking) → self-query filters ("P1 database issues in production") and query expansion → BM25 ∥ dense → Reciprocal Rank Fusion → cross-encoder rerank → calibrated confidence gate.
4. **Answer:** a grounded prompt to **gpt-4o-mini via the course OpenAI gateway**, then free **OpenRouter** models (fallback chain + circuit breaker); if no model answers, the **ML answer selector** picks the documented fix. Citations and risky actions are validated; a fix-accuracy score and triage are attached.
5. **Workflow:** 9 agents talk over **A2A** (JSON-RPC), orchestrated by a **LangGraph** state graph: triage → L1 → RCA → L2 → problem record → L3. Tickets, queues, SLA timers and audit live in a **SQLAlchemy ORM** database.
6. **Learning:** ratings boost ranking, "did the fix work?" adjusts fix accuracy, knowledge gaps become AI-drafted articles, and approved articles are hot re-indexed.
7. **Streaming and observability:** every domain event goes to **Kafka** (or an equivalent local log); consumers raise major-incident and SLA alerts; **LangSmith** traces each answer and Rex turn; Prometheus metrics and JSON logs.

Full architecture and design decisions: [Architecture_and_Design.pdf](Architecture_and_Design.pdf) and [docs/design.md](docs/design.md).

## 5. Results
Measured by `python -m app.evaluation.run_eval --gate` (64 hand-written queries: 50 paraphrases, 8 error-code queries, 6 out-of-scope/injection; CPU laptop). **11/11 quality gates pass**, and CI fails if one regresses. Full report: [reports/eval_report.md](reports/eval_report.md).

| Retrieval configuration | Hit@1 | Hit@5 | MRR@10 | nDCG@10 | p95 latency |
|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.948 | 0.914 | 0.862 | 4 ms |
| Dense only | 0.845 | 0.931 | 0.880 | 0.814 | 30 ms |
| Hybrid (RRF) | 0.897 | 0.931 | 0.914 | 0.869 | 32 ms |
| Hybrid + rerank | 0.948 | 0.983 | 0.960 | 0.920 | 426 ms |
| **Hybrid + rerank + expansion (production)** | **0.966** | **1.000** | **0.980** | **0.944** | **410 ms** |

| Area | Result |
|---|---|
| Safety | 100% of out-of-scope and injection queries refused; 0% false refusals; 0 of 1,000 KB rows flagged by the guardrails |
| Answers | 100% grounded, 100% citation coverage, 0 invalid citations; root cause correct 96.6% |
| ML fallback (no LLM) | Correct failure pattern for 98.3% of unseen questions (hand-written rule: 89.7%) |
| Triage (unseen queries) | Category 91.4%, team 87.9% |
| Rex | 100% of simulated conversations resolved, right cause first 98.3%, 1.07 steps; intents 92% |
| Analytics | 46,606 real tickets in ~4 s; covering indexes make dashboard queries ×13 faster |

## 6. Brief requirements and what goes beyond them
| Brief task | Delivered |
|---|---|
| **1. Data preparation** | Seed file profiled (143/150 duplicates, 85 wrong labels) → 1,000-incident KB with 50 failure patterns and 101 root causes; real ServiceNow ETL with 8 quality gates; documented in `docs/data_preparation.md` |
| **2. Search + resolution** | Semantic + keyword hybrid search, metadata and self-query filters, grounded cited resolutions, REST API |
| **3. Classification, routing, escalation** | Triage (category, priority, team), reranking, resolution-time prediction, fix-accuracy score, LLM validation, L1-L3 handoff, A2A agents, root-cause analysis |
| **4. Evaluation + UI + feedback** | Evaluation harness with 11 gates, Next.js front end, ratings, fix outcomes, knowledge gaps |
| **5. Architecture + design** | Architecture diagram (PDF/JPEG), design decisions and trade-offs, runnable code, documentation |

**Beyond the brief:** Rex troubleshooting chatbot · ML answer selector (fallback level 3) · role-based access with tiers, audit log and login throttling · knowledge governance with a curator agent · layered guardrails · LangGraph + LangChain + LangSmith · MCP server (6 tools for AI assistants) · Kafka event streaming with alerting consumers · SQL warehouse analytics · SQLAlchemy ORM + Alembic · CI, Linux/PowerShell scripts.

## 7. Technology
| Layer | Technology |
|---|---|
| Backend | Python 3.10+, FastAPI, Pydantic v2, JWT + PBKDF2, Prometheus |
| Database | **SQLAlchemy 2.0 ORM** + **Alembic** over SQLite (WAL; Postgres via `DATABASE_URL`); SQLite warehouse |
| Search | rank_bm25, sentence-transformers (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`), ChromaDB |
| Generation | OpenAI gateway (gpt-4o-mini, httpx) → OpenRouter free models via the OpenAI SDK (nemotron → qwen → gemma → router), JSON repair, LLM judge |
| Machine learning | scikit-learn: TF-IDF + logistic regression, kNN, gradient boosting (quantile, classifier, answer selector), joblib |
| Agents | LangGraph `StateGraph`, A2A (Agent Cards, JSON-RPC `tasks/send`), LangChain retriever + tools, MCP server |
| Streaming | Apache Kafka via kafka-python (any broker via `KAFKA_BOOTSTRAP_SERVERS`); local event-log fallback, the default |
| Observability | LangSmith, JSON logs with request ids, Prometheus `/metrics`, audit log |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind v4, lucide icons |
| Operations | GitHub Actions CI, pytest, ruff, PowerShell/Bash setup-start-stop scripts, Makefile |

## 8. Quick start
Full, beginner-friendly instructions: **[SETUP.md](SETUP.md)**. Needs Python 3.10-3.12, Node.js 20+ and Git.
```bash
git clone https://github.com/joel2995/AI-Powered-Incident-Knowledge-Base-Assistant.git
```
```bash
cd AI-Powered-Incident-Knowledge-Base-Assistant/ai-powered-incident-knowledge-base-assistant
```
```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
```bash
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
Linux/macOS: `bash scripts/setup.sh` and `bash scripts/start.sh`. Then open **http://localhost:3100** and sign in:

| Account | Role | Password (from `.env`) |
|---|---|---|
| `l1.engineer` / `l2.engineer` / `l3.engineer` | Engineer, tier L1 / L2 / L3 | `DEMO_ENGINEER_PASSWORD` |
| `admin` | Knowledge-base admin | `DEMO_ADMIN_PASSWORD` |

Optional: put your OpenAI gateway learner key in `.env` (`LLM_GATEWAY_API_KEY=…`, and optionally `OPENROUTER_API_KEY=…`), restart the API and check with `python scripts/check_llm.py`. Without keys everything works; answers come from the ML fallback.

**API example** (service key; interactive docs at http://localhost:8000/docs):
```bash
curl -X POST http://localhost:8000/api/v1/resolve -H "Content-Type: application/json" -H "X-API-Key: dev-key" -d "{\"query\": \"Users report the application freezes when they update records\"}"
```
The response contains ranked `results` (with score breakdowns), a `resolution` (summary, steps with `INC-…` citations, root causes), `validation`, `fix_accuracy`, `triage`, `guardrails` and `llm_meta` (model and fallback level). Rex: `POST /api/v1/rex/conversations` with a user token (see [docs/api.md](docs/api.md)).

## 9. Documentation
| Document | For | Contents |
|---|---|---|
| [SETUP.md](SETUP.md) | New users | Prerequisites, clone, automatic/manual setup, start, verify, API keys, Kafka, troubleshooting |
| [RUN_GUIDE.md](RUN_GUIDE.md) | Operators | Roles and escalation, configuration, MCP, evaluation, Kafka, LangSmith |
| [TESTING_GUIDE.md](TESTING_GUIDE.md) · [PDF](docs/ResolveX_Testing_Guide.pdf) | Testers | Every feature with exact input and expected result, incl. Rex for L1/L2/L3/admin, the LLM chain, Kafka, LangSmith and LangGraph |
| [docs/ResolveX_Documentation.pdf](docs/ResolveX_Documentation.pdf) | Everyone | **Complete documentation** in one PDF |
| [Architecture_and_Design.pdf](Architecture_and_Design.pdf) | Reviewers | Architecture diagram, data flow, design decisions and trade-offs |
| [docs/Tester_Walkthrough.pdf](docs/Tester_Walkthrough.pdf) | Non-technical testers | Plain-language click-by-click walkthrough |
| [docs/design.md](docs/design.md) · [docs/ai_components.md](docs/ai_components.md) · [docs/data_preparation.md](docs/data_preparation.md) · [docs/model_selection.md](docs/model_selection.md) · [docs/model_card.md](docs/model_card.md) · [docs/streaming_and_analytics.md](docs/streaming_and_analytics.md) · [docs/evaluation.md](docs/evaluation.md) · [docs/api.md](docs/api.md) | Developers | Topic deep-dives |

## 10. Project structure
```
app/
  main.py         FastAPI app (lifespan: database init, engine, event bus)
  engine.py       composition root: indexes, models, LLM client, feedback store (loaded once)
  api/            REST v1 (search, resolve, triage, RCA, insights), workspace (auth, tickets, KB, admin), Rex, A2A
  assistant/      Rex: diagnosis, questions, step guidance, actions (rex.py), intent classifier (rex_nlu.py), store
  agents/         A2A protocol, 9 agents, LangGraph L1->L3 graph, native orchestrator
  core/           settings, logging, security (JWT, RBAC, rate limit), guardrails, metrics
  db/             SQLAlchemy 2.0: engine + JSON type (base.py), 11 ORM models (models.py), schema bootstrap
  evaluation/     evaluation harness + scorecard, Rex simulation, LangSmith experiments
  events/         event bus: Kafka producer / local event log, log shipping
  feedback/       query log, ratings, fix outcomes, knowledge gaps
  ingestion/      load -> validate -> clean -> mask -> documents
  integrations/   LangChain retriever + tools
  llm/            OpenRouter client (cache, routing, chain, breaker, health check), prompts
  observability/  LangSmith tracing + feedback
  retrieval/      BM25, embeddings, ChromaDB, filters, expansion, reranker, hybrid search, index build
  services/       resolution, ML answer selector, triage, ML models, quality, RCA
  streaming/      consumer groups (warehouse sink, major-incident detector, SLA monitor), replay producer
  workspace/      users, tickets + escalation, KB governance, audit
web/              Next.js 16 app: pages, server-side API proxy, components (Rex, brand, charts, command palette)
migrations/       Alembic migrations for the operational database
pipelines/        itsm_etl (ServiceNow ETL -> warehouse), analytics (optimised SQL + scikit-learn)
mcp_server/       MCP server (6 tools over JSON-RPC stdio)
scripts/          setup/start/stop, dataset, index, training, LLM check, smoke test, diagram and PDF generators
tests/            109 unit, integration and system tests (temporary DB, fake LLM transport)
data/             raw (seed file, ServiceNow export) and processed (KB, eval queries, calibration)
docs/             documentation, architecture diagram, PDFs
reports/          evaluation, analytics and data-quality reports
notebooks/        01_eda.ipynb (exploratory data analysis)
```

## 11. Configuration
All settings are environment variables in `.env` (copy `.env.example`); restart the API after changes.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_GATEWAY_API_KEY` / `LLM_GATEWAY_URL` | empty / `https://keygateway1.arshnivlabs.com` | Course OpenAI gateway (gpt-4o-mini), fallback level 1 |
| `OPENROUTER_API_KEY` | empty | OpenRouter free models, level 2 (level 1 when no gateway key). No key at all = ML fallback answers |
| `LLM_PRIMARY_MODEL` / `LLM_FALLBACK_MODELS` | `nvidia/nemotron-3-super-120b-a12b:free` / qwen, gemma, dots, `openrouter/free` | Free models in fallback order |
| `LLM_VALIDATOR_MODEL` | `google/gemma-4-26b-a4b-it:free` | Independent judge model |
| `LLM_TIMEOUT_S` / `LLM_TOTAL_BUDGET_S` | `45` / `75` | Per call / whole chain; after the budget the ML fallback answers |
| `LLM_MODE` | `auto` | `offline` forces the ML fallback |
| `DATABASE_URL` | `sqlite:///storage/workspace.db` | Operational database (any SQLAlchemy URL) |
| `EMBEDDING_MODEL` / `RERANKER_MODEL` | bge-small-en-v1.5 / ms-marco-MiniLM-L-6-v2 | Local models |
| `OOD_THRESHOLD` | `0.40` | Minimum confidence to answer (tuned in the evaluation sweep) |
| `AGENT_ENGINE` | `langgraph` | `langgraph` or `native` (same decisions) |
| `EVENT_BUS` / `KAFKA_BOOTSTRAP_SERVERS` | `file` / `localhost:9092` | `kafka`, `file` (local event log) or `off` |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | `false` / empty | LangSmith tracing (inputs masked) |
| `SERVICE_API_KEY` | `dev-key` | Machine-to-machine key (MCP, scripts, CI). **Change outside local dev** |
| `DEMO_ADMIN_PASSWORD` / `DEMO_ENGINEER_PASSWORD` | see `.env.example` | Demo accounts, set on first start only |

## 12. Data
| File | Description |
|---|---|
| `data/raw/seed_incident_response_150.xlsx` | Provided seed file: 150 rows, only 7 unique incidents, 85 mislabelled |
| `data/raw/external/ITSM_data.csv` | 46,606 real ServiceNow tickets (calibration + warehouse analytics) |
| `data/processed/incident_kb_1000.csv` / `.xlsx` | Knowledge base: 1,000 incidents × 42 fields (150 cleaned seed rows + 850 calibrated synthetic incidents); the workbook adds a data dictionary |
| `data/processed/eval_queries.csv` | 64 labelled, hand-written evaluation queries |
| `data/processed/kb_additions.csv` | Articles approved in the app (appended at runtime) |

Details: [docs/data_preparation.md](docs/data_preparation.md) and [notebooks/01_eda.ipynb](notebooks/01_eda.ipynb).

## 13. Quality: tests, evaluation, CI
| Check | Command | Result |
|---|---|---|
| Lint | `ruff check app tests scripts pipelines mcp_server` | clean |
| Tests | `pytest` | 109 passed (never calls the real LLM) |
| Evaluation gate | `LLM_MODE=offline python -m app.evaluation.run_eval --gate` | 11/11 gates |
| Smoke test (running API) | `bash scripts/smoke_test.sh` | 11 passed |
| LLM live check | `python scripts/check_llm.py` | per-model status + fallback level |
| CI (GitHub Actions) | on every push | lint, ETL, analytics, index, training, tests, evaluation gate; web type-check and build |

## 14. Limitations and roadmap
- 850 of the 1,000 incidents are synthetic (calibrated on real data). A real ServiceNow export with resolution notes can replace them; rerun `build_index` and `train_models`.
- The gateway caps output at 500 tokens per call; free OpenRouter models are rate-limited (about 50 requests/day) and take 10-40 s. The ML fallback covers outages and quota.
- Priority from free text reaches ~48% exact accuracy; it is tuned for P1/P2 recall and backed by explicit high-impact rules.
- Single instance: the cache and rate limiter are in-process. For multiple replicas: Postgres via `DATABASE_URL`, Redis, a 3-broker Kafka cluster, and SSO (OIDC) with the same role model.

## Acknowledgements
- Brief and seed data: Prodapt training programme.
- Calibration data: [ITSM-Incident-Management](https://github.com/AkshayDusad/ITSM-Incident-Management) and [ML-Incident-Management](https://github.com/san-git/ML-Incident-Management).
