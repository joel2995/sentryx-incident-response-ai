# ResolveX Run & Configuration Guide

Everything needed to set up, run and check **ResolveX** (the AI-Powered Incident Knowledge Base Assistant) and its chatbot **Rex**: backend, database, data pipeline, models, frontend, MCP server. It also explains **who uses the system and how**: roles, the L1 → L2 → L3 escalation, and who adds knowledge.

> **New here?** First-time installation is covered step by step in [SETUP.md](SETUP.md); this guide focuses on roles, configuration and operations. Complete documentation: [docs/ResolveX_Documentation.pdf](docs/ResolveX_Documentation.pdf).

All commands run from the **project root** (`ai-powered-incident-knowledge-base-assistant/`) unless a step says `cd web`. Commands are shown for **Windows PowerShell**; Linux/macOS/Git Bash equivalents are in the notes.

---

## 1. What you are running

| Part | Technology | Port | Started with |
|---|---|---|---|
| Backend API (microservice) | Python · FastAPI · Uvicorn | 8000 | `uvicorn app.main:app --port 8000` |
| Frontend | Next.js 16 · React 19 · TypeScript · Tailwind | 3100 | `npm run dev` (in `web/`) |
| Databases | SQLite through the **SQLAlchemy 2.0 ORM** + **Alembic**: `storage/workspace.db` (users, tickets, KB approvals, audit, Rex conversations, query log, feedback); `storage/warehouse.db` (cleaned ServiceNow data) | – | Created/migrated automatically on API start (`DATABASE_URL` to change) |
| Vector index | ChromaDB + BM25 in `storage/index/` | – | `python scripts/build_index.py` |
| ML models | scikit-learn in `storage/models/` | – | `python scripts/train_models.py` |
| LLM | OpenRouter (free models) with a fallback chain | – | Key in `.env` |
| MCP server | JSON-RPC over stdio | – | `python -m mcp_server.server` |
| Event streaming | Kafka producer in the API + consumer groups (local event log without a broker) | 9092 | `docker compose up -d kafka` (optional) |
| Rex (troubleshooting chatbot) | Bayesian diagnosis + guided steps + ML intent classifier + LangGraph turn graph; conversations stored per ticket | – | Starts with the API |

**Models** (all free; chosen by benchmark, see `docs/model_selection.md`):
- **LLM chain:** `nvidia/nemotron-3-super-120b-a12b:free` → `qwen/qwen3.8-27b:free` → `google/gemma-4-31b-it:free` → `dots-studio/dots-3-note-preview:free` → `openrouter/free` → **ML answer selector** (no LLM; serves the best documented fix).
- **Validator:** `google/gemma-4-26b-a4b-it:free`.
- **Embeddings:** `BAAI/bge-small-en-v1.5` (local).
- **Reranker:** `cross-encoder/ms-marco-MiniLM-L-6-v2` (local).

---

## 2. Who uses it: roles, escalation and knowledge (read this first)

### 2.1 Roles
The system has **two roles**. Engineers also have a **support tier**.

| Account (demo) | Role | Tier | Who they are | What they can do |
|---|---|---|---|---|
| `l1.engineer` | engineer | **L1** | Service desk: first responder | Ask/Resolve, triage, open and work tickets, **escalate to L2**, propose KB articles |
| `l2.engineer` | engineer | **L2** | Technical specialist (DBA, network, SRE) | Same, works the **L2 queue**, uses root-cause analysis, **escalates to L3** |
| `l3.engineer` | engineer | **L3** | Engineering expert | Same, works the **L3 queue**, gets the **ITIL problem record**, delivers the permanent fix |
| `admin` | admin | – | Knowledge-base owner / team lead | Everything above, plus: **approve / edit / reject / publish** KB articles, write articles directly, users & roles, evaluation, feedback analytics, audit log, system health, re-index |

Passwords are set in `.env` (`DEMO_ADMIN_PASSWORD`, `DEMO_ENGINEER_PASSWORD`; defaults are in `.env.example`). All three engineers share the engineer password. Admins can add more users and choose their tier in **Users & roles**.

**Why this design:** the project brief requires "a simple front-end for an end user" plus L1–L3 handoff. A tier per engineer makes the L1 → L2 → L3 handoff *real*: tickets move between people's queues. A separate admin role keeps the knowledge base trustworthy, because nothing is published without review. A login is not required by the brief; it is our enterprise addition (role-based access + audit trail).

### 2.2 How escalation works (L1 → L2 → L3)
```
New ticket ──► auto-triage (category, priority, team, SLA, ETA, duplicate check, suggested fix)
   │            enters at L1 (service desk); P1 and Security go straight to L2
   ▼
 L1 engineer: applies the KB fix ── fixed? ──► Resolve (+ propose it as a KB article)
   │ not fixed → "Escalate to L2" (+ reason)
   ▼   agents build: handoff packet (steps tried, evidence, SLA clock) + root-cause hypotheses
 L2 engineer (least-busy L2 is auto-assigned; also visible in the "L2 queue"): diagnostics guided by RCA
   │ not fixed → "Escalate to L3" (+ reason)
   ▼   agents add: ITIL problem-record draft + change request (permanent fix, prevention)
 L3 engineer: permanent fix ──► Resolve (+ propose KB article)
```
- Escalation always moves **exactly one tier**. There is nothing above L3.
- Every step is recorded in the ticket's **activity timeline** and in the **audit log**.
- The *Escalate (L1 → L3)* page is a **simulation**: it runs the whole agent chain on any text, without a ticket, to show the A2A agents at work.

### 2.3 Who adds knowledge, and how
**Engineers propose; admins approve.** There are four ways in, and all but the last go through review:

| Route | Who | How |
|---|---|---|
| **Resolve a ticket → "Propose this fix as a KB article"** | Any engineer | Tick the box in the Resolve form. The ticket's root cause and working steps become a proposal. |
| **Propose article page** (also offered when the KB has no answer) | Any engineer | Fill in title, symptoms, root cause and steps |
| **Knowledge gaps → Draft with AI** | Admin | Weak or down-voted questions → an LLM drafts an article → submit for approval |
| **Write article** (admin only) | Admin | Published immediately |

Every proposal is first checked by the **knowledge-curator agent**:
- a near-duplicate search against existing articles;
- completeness checks;
- a personal-data (PII) check;
- a recommendation (approve / review / merge).

The **admin** then reviews it in *Knowledge base → Approval queue*, can **edit** any field, and **approves** or **rejects** it with a note. On approval the article is written to `data/processed/kb_additions.csv`, and a **background re-index** makes it searchable within seconds, with no restart.

---

## 3. Prerequisites
- **Python 3.10–3.12**: check with `python --version`.
- **Node.js 20+** (includes npm): check with `node -v`.
- **Internet on first run**: downloads ~200 MB of models from Hugging Face and npm packages.
- **OpenRouter API key** (optional but recommended): https://openrouter.ai/keys. Without it (or when the free quota is used up) the app still works: the **ML answer selector** serves the best documented fix, with citations.
- **Docker Desktop**: optional, only for the Docker route (section 9).

---

## 4. One-time setup

> **Shortcut:** `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1` (Windows) or `bash scripts/setup.sh` (Linux/macOS/Git Bash) runs steps 4.1–4.6 for you.

### 4.1 Python environment
(You have already done this.)
```bash
python -m venv .venv
```
```bash
.venv\Scripts\Activate.ps1
```
```bash
pip install -r requirements.txt
```
Git Bash: `source .venv/Scripts/activate` · Linux/macOS: `source .venv/bin/activate`. Keep the venv **activated** for every Python command below. Check it:
```bash
python -c "import fastapi, chromadb, sentence_transformers, rank_bm25, truststore; print('ok')"
```

### 4.2 Configuration
Backend (`.env` in the project root):
```bash
copy .env.example .env
```
Edit `.env`:

| Variable | Set to | Notes |
|---|---|---|
| `OPENROUTER_API_KEY` | `sk-or-v1-...` | Enables LLM answers. Never commit it (`.env` is git-ignored). |
| `LLM_PRIMARY_MODEL`, `LLM_FALLBACK_MODELS`, `LLM_VALIDATOR_MODEL` | Leave the defaults | Benchmarked free models. For speed: `LLM_PRIMARY_MODEL=openai/gpt-4o-mini` (paid). |
| `SERVICE_API_KEY` | A secret of your choice | Machine access (MCP server, scripts, CI). |
| `DEMO_ADMIN_PASSWORD`, `DEMO_ENGINEER_PASSWORD` | Your choice | Used **only when accounts are first created**. After that, change passwords in the app. |
| `DATABASE_URL` | Leave empty | Empty = `sqlite:///storage/workspace.db`. Any SQLAlchemy URL works (e.g. Postgres); then run `alembic upgrade head`. |

Frontend (`web/.env.local`):
```bash
copy web\.env.local.example web\.env.local
```
It only needs `API_URL=http://localhost:8000`. Users sign in, and the web server forwards their session token to the API; no API key is stored in the frontend.

### 4.3 Data engineering: clean the raw ServiceNow export
```bash
python -m pipelines.itsm_etl
```
Extract → profile → clean (mixed date formats, 3,811 negative durations, 3,897 close-before-open, corrupted handle time, "NS" impact, Dutch labels) → **8 quality gates** → load into `storage/warehouse.db` → calibration statistics.
**Expect:** `"quality_gates_failed": []`. The report is at `reports/data_quality_itsm.md`.

### 4.4 Build the knowledge base (optional)
```bash
python scripts/build_dataset.py
```
Regenerates the same 1,000-row KB (deterministic, seed 42). `scripts/patterns.py` is the failure-pattern catalogue it imports; **never run `patterns.py` directly**.

### 4.5 Build the search index
```bash
python scripts/build_index.py
```
Validates rows, redacts PII, embeds with bge-small, and builds BM25 + ChromaDB. **Expect:** `"rows": 1000` (more if articles were published), `"chroma": true`.

### 4.6 Train the ML models
```bash
python scripts/train_models.py
```
Trains triage, resolution-time and SLA-risk models, then the **ML answer selector** (the level-3 fallback; ~6 min, it runs retrieval
for ~800 training queries). Each run is logged to `storage/models/runs.jsonl` and writes `docs/model_card.md`. Rex's intent
classifier trains itself in under a second on first use (`storage/models/rex_intent.joblib`).

### 4.6a Warehouse analytics (optional, ~5 s)
```bash
python -m pipelines.analytics
```
Optimised SQL (fact table, covering indexes, window functions) + a scikit-learn model over the 46,606 real tickets. Expect a ×10+
speed-up table and `reports/analytics_report.md`; the results appear on **Insights → Real-ticket analytics**.

### 4.7 Run the tests
```bash
pytest
```
**Expect: all tests pass** (103, 6-8 min). Tests never call the real LLM; they use a fake transport.

### 4.8 Frontend dependencies
```bash
cd web
```
```bash
npm install
```

---

## 5. Start the application

> **Shortcut:** `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` opens both servers in new windows. Linux/macOS: `bash scripts/start.sh` (stop with `bash scripts/stop.sh`).

**Terminal 1: backend** (project root, venv active):
```bash
uvicorn app.main:app --port 8000
```
Wait for `Application startup complete` (~30 s while models load).

**Terminal 2: frontend:**
```bash
cd web
```
```bash
npm run dev
```
Open **http://localhost:3100** and sign in.

---

## 6. Check that everything works

### 6.1 Automatic smoke test (API running)
From Git Bash (or WSL):
```bash
bash scripts/smoke_test.sh
```
It checks health, hybrid search, out-of-scope refusal, a grounded resolution, engineer sign-in, that engineers are blocked from admin (403), ticket creation with triage, the admin overview and the MCP tool list. **Expect: 10 passed, 0 failed.**

### 6.2 Manual checks in the browser

| URL | Expected |
|---|---|
| http://localhost:8000/health | `{"status":"ok"}` |
| http://localhost:8000/ready | `"incidents": 1000+`, `"reranker": true`, `"llm": {"enabled": true …}` |
| http://localhost:8000/docs | Swagger UI: every endpoint, grouped (auth, tickets, knowledge, admin, a2a) |

### 6.3 Demo walkthrough, one role at a time

**As `l1.engineer` (service desk):**
1. **Ask:** click *Records freeze* → the Resolve page shows cited steps, root-cause shares, a fix-accuracy score and triage. The answer source says which model answered, or that the ML fallback did (level 3).
2. Type `How do I apply for annual leave?` → **refused** (out of scope), with an offer to *Propose a knowledge article*.
3. Back on a real answer → **Create ticket with this fix** → the ticket opens at **L1**, auto-triaged, with an SLA countdown.
4. **Escalate to L2** with a reason → the ticket moves to `l2.engineer`, with a handoff packet and root-cause hypotheses.
5. **Propose article** page → submit an article → the toast shows the curator agent's recommendation.
6. `Ctrl + K` → quick actions (jump to pages, type a ticket number, or ask a question).
7. **Rex** (round avatar button, bottom-right): type *Users say the app freezes when they save records* → Rex shows cause probabilities, asks *Did it start right after a change?* → pick an answer → it guides **Step 1 of 4** (cited). Reply *didn't work* (typed or button) → next step. **Escalate** → Rex creates the ticket and hands it to L2 with everything tried.

**As `l2.engineer`:** *Tickets → L2 queue* → open the ticket → **Troubleshoot with Rex → Open Rex for this ticket**: a catch-up ("Picking up from L1", steps tried, diagnostic checks) and the next untried step. **Claim** → **Escalate to L3** → the ITIL **problem record** appears.

**As `l3.engineer`:** *Tickets → L3 queue* → open → Rex shows the history + **recurrence** → *Draft problem record*. **Resolve** (pre-filled from the suggestion) → tick *Propose as KB article* → done.

**As `admin`:**
1. **Overview:** KPIs, major-incident alerts, "needs your attention", recent activity.
2. **Knowledge base → Approval queue:** see the curator agent's review → edit → **Approve & publish** → the index updates in seconds. Ask the question again, and the new article is found.
3. **Knowledge base → Write article:** publish directly.
4. **Users & roles:** create a user, change an engineer's tier, disable an account.
5. **Evaluation:** the 11-gate scorecard, retrieval ablation, ML fallback vs rule, Rex (intent accuracy + simulated conversations). **Feedback / Audit log** as before.
6. **System → Test LLM chain:** live status of every model and which fallback level answered; event streaming (Kafka) with alerts; LangSmith status.
7. **Rex:** open a solved ticket → *Propose KB article* (drafted from the conversation into the approval queue); type *show knowledge gaps* in the Rex panel.

---

## 7. MCP server: use the KB from AI assistants
With the API running, test it:
```bash
python -m mcp_server.server
```
(It waits for JSON-RPC on stdin; press Ctrl+C to exit.) The tools are: `search_incidents`, `resolve_incident`, `triage_ticket`, `root_cause_analysis`, `create_ticket`, `get_incident`.

**Claude Desktop / Cursor config** (use your absolute paths):
```json
{
  "mcpServers": {
    "incident-kb": {
      "command": "D:\\AI-Powered-Incident-Knowledge-Base-Assistant\\ai-powered-incident-knowledge-base-assistant\\.venv\\Scripts\\python.exe",
      "args": ["D:\\AI-Powered-Incident-Knowledge-Base-Assistant\\ai-powered-incident-knowledge-base-assistant\\mcp_server\\server.py"],
      "env": { "IKB_API_URL": "http://localhost:8000", "IKB_API_KEY": "<your SERVICE_API_KEY>" }
    }
  }
}
```

---

## 8. Evaluation and "is the LLM working?"
**Is the LLM working right now?**
```bash
python scripts/check_llm.py
```
It calls every model of the chain live (OK/FAIL, latency, error), then answers one real question and prints which **fallback level**
answered (1-2 = OpenRouter model, 3 = ML fallback). A `Hint:` line explains the usual problems: *daily free quota used up* (429
`free-models-per-day`, resets 00:00 UTC; a one-time $10 credit raises it to 1,000/day), *invalid key* (401) or *model removed* (404).
The same check is the **Test LLM chain** button on Admin → System.

**Full evaluation** (LLM offline, so it doesn't spend free-tier quota; `--gate` fails if any quality gate regresses):
```bash
$env:LLM_MODE="offline"; python -m app.evaluation.run_eval --gate
```
Bash: `LLM_MODE=offline python -m app.evaluation.run_eval --gate`. Expect `Scorecard: 11/11 quality gates passed`.

For a small **live-LLM faithfulness check** (10 questions, LLM judge):
```bash
python -m app.evaluation.run_eval --limit 10 --judge
```
Results are written to `reports/eval_report.md` and shown on the admin **Evaluation** page.

---

## 9. Docker (alternative)
**What it is for.** Docker packages the application with everything it needs (Python 3.11, CPU-only PyTorch, the models, the built index) into *images*, so it runs the same on any machine or server with one command. It is **optional**: day-to-day you run the app directly (section 10). Docker is the deployment/demo route and shows the Linux/DevOps part of the syllabus.

| File | Purpose |
|---|---|
| `Dockerfile` | Backend image: Debian-slim + Python 3.11, CPU PyTorch, requirements; runs the ETL, builds the index and trains the models **at build time**; runs as the non-root user `appuser`; `HEALTHCHECK` on `/health` |
| `web/Dockerfile` | Frontend image, two stages: `npm ci` + `next build` (standalone output), then a small Node 22 Alpine runtime as the non-root `node` user, with a health check |
| `docker-compose.yml` | Starts **kafka** (KRaft broker, 9092), **api** (8000, `EVENT_BUS=kafka`), **stream-consumer** (Kafka consumer group) and **web** (Next.js, 3100). The `streaming` profile adds **kafka-ui** (8080) |
| `.dockerignore`, `web/.dockerignore` | Keep secrets (`.env`), local databases, `node_modules`, `.next` and caches out of the images |

Volumes: `kb-storage` (databases, index, models, event log), `kb-data` (admin-approved articles, analytics) and `kafka-data` (topics) survive `docker compose down` and rebuilds. The `.env` file is passed at runtime (`env_file`), never copied into an image.

**Step 1 - is Docker installed?**
```bash
docker --version
```
```bash
docker compose version
```
**Step 2 - is the Docker engine running?** Start **Docker Desktop** from the Start menu and wait for "Engine running", then:
```bash
docker info
```
(An error mentioning `dockerDesktopLinuxEngine` means Docker Desktop is not started.)

**Step 3 - check the compose file** (works even without the engine):
```bash
docker compose config --services
```
Expect `kafka`, `api`, `stream-consumer`, `web` (add `--profile streaming` to also list `kafka-ui`).

**Step 4 - build and start** (stop your local uvicorn/npm first - they use the same ports 8000/3100). The first build takes ~10-15 min and downloads a few GB:
```bash
docker compose up --build -d
```
**Step 5 - verify**
```bash
docker compose ps
```
Expect kafka, api, stream-consumer and web running, with kafka, api and web **(healthy)**.
Kafka UI: `docker compose --profile streaming up -d kafka-ui`, then http://localhost:8080.
```bash
bash scripts/smoke_test.sh http://localhost:8000
```
Expect 10 passed. Then open http://localhost:3100 and sign in as usual (API docs: http://localhost:8000/docs).
```bash
docker compose logs -f api
```
```bash
docker compose exec api whoami
```
Expect `appuser` (not root).

**Stop:** `docker compose down` (keeps data) or `docker compose down -v` (also deletes the volumes = a clean reset).

---

## 9a. Kafka and LangSmith
Full explanation: `docs/streaming_and_analytics.md` and `docs/ai_components.md`. Everything works **without** a Kafka broker
(`EVENT_BUS=file`, the default local event log with the same semantics).
```bash
python -m pipelines.itsm_etl
```
```bash
python -m app.streaming.replay --limit 3000
```
Producer: streams 3,000 real ServiceNow tickets as events (expect `events: 5835`).
```bash
python -m app.streaming.consumers --clock event
```
Consumer group: expect about `117` major-incident alerts and `1,592` SLA breaches, and every event in the warehouse sink. Run it again →
`events: 0` (offsets committed). Alerts appear on **Admin → System → Event streaming** and the Admin overview.
```bash
python -m pipelines.analytics
```
Adds the stream metrics to **Insights → Real-ticket analytics**.

**With a real Kafka broker** (Docker Desktop running):
```bash
docker compose up -d kafka
```
Set `EVENT_BUS=kafka` in `.env`, restart the API (Admin → System shows *Kafka connected · localhost:9092*), then keep a consumer running:
```bash
python -m app.streaming.consumers --follow
```
Create a ticket in the web app: the consumer processes it within seconds. Browser view of topics and consumer lag:
```bash
docker compose --profile streaming up -d kafka-ui
```
(http://localhost:8080).

**LangSmith:** create a free account at smith.langchain.com, set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY=...` in `.env`, restart the
API, ask a question and open the project `incident-kb-assistant` in LangSmith: the trace shows retrieval → triage → each LLM call (masked).
Rate the answer 👍 and the rating appears as feedback on that trace. Evaluation experiment:
```bash
python -m app.evaluation.langsmith_eval
```

---

## 10. Everyday use
1. **Terminal 1:** activate the venv, then run `uvicorn app.main:app --port 8000`.
2. **Terminal 2:** `cd web`, then `npm run dev`.
3. Open http://localhost:3100.

Re-run `build_index.py` / `train_models.py` only if you change the dataset. Articles approved in the app are indexed automatically. **Restart uvicorn after editing `.env`.**

---

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| Answers say "LLM unavailable - ML answer selector" | No model answered. Run `python scripts/check_llm.py` (or Admin → System → Test LLM chain): it names the cause - daily free quota used up (429 `free-models-per-day`, resets 00:00 UTC), invalid key (401) or removed model (404). The ML fallback keeps answering with cited, documented fixes meanwhile. |
| Answers are slow (10–20 s) | Normal for free models. For demos, use `openai/gpt-4o-mini`, or rely on the cache (repeat questions are instant). |
| "Session expired or invalid - please sign in again" | Sessions last 8 h (`JWT_TTL_MINUTES`). Sign in again. |
| Can't sign in with the demo password | Demo passwords apply only when the account is **first created**. Reset it as admin in *Users & roles*, or delete `storage/workspace.db` to recreate all demo accounts. |
| Rex button not visible | It is the small round robot avatar at the bottom-right; it hides while the panel is open. Hard-refresh the browser after an update. |
| `alembic` says the database is not up to date | Run `alembic upgrade head`. (On start the API itself creates missing tables/columns/indexes and stamps the Alembic revision.) |
| "Too many failed sign-in attempts" | 5 failures in 5 min per username. Wait 5 minutes. |
| `address already in use` | Another app is on 8000 or 3100. For the API: `--port 8001` + `API_URL=http://localhost:8001` in `web/.env.local`. For the web app: `npx next dev -p 3200`. |
| Web shows "Cannot reach the API" | Start the backend first (Terminal 1). |
| `CERTIFICATE_VERIFY_FAILED` (corporate network) | `truststore` (in requirements) uses the Windows certificate store automatically. Make sure the venv is active. |
| `ModuleNotFoundError` | The venv is not activated in that terminal. |
| An engineer sees "This page is for knowledge-base admins" | Expected: admin pages need the admin role. |
