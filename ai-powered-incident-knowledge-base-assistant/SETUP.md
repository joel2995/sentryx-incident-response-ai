# ResolveX Setup Guide: from a fresh machine to a running app

This guide takes a **new user** from nothing to a running **ResolveX** (the AI-Powered Incident Knowledge Base Assistant, with the **Rex** chatbot) on their own computer. Follow it top to bottom; every step says what to run and what you should see.

| You will end up with | Where |
|---|---|
| Web app (sign in, Ask, Resolve, Tickets, Rex, Admin console) | http://localhost:3100 |
| REST API + interactive API docs | http://localhost:8000/docs |
| Search index, ML models, operational database | `storage/` (created by setup) |

**Time needed:** about 20-30 minutes on first setup (mostly downloads and model training), then ~30 s to start each day.

Other guides: [README.md](README.md) (what the project is) · [RUN_GUIDE.md](RUN_GUIDE.md) (roles, configuration, operations) · [TESTING_GUIDE.md](TESTING_GUIDE.md) (check every feature) · [docs/ResolveX_Documentation.pdf](docs/ResolveX_Documentation.pdf) (complete documentation).

---

## 1. Prerequisites

| Software | Version | Check with | Get it |
|---|---|---|---|
| **Python** | 3.10, 3.11 or 3.12 (3.13 not yet tested) | `python --version` | https://www.python.org/downloads/ - on Windows tick **"Add python.exe to PATH"** |
| **Node.js** (includes npm) | 20 or newer | `node -v` and `npm -v` | https://nodejs.org (LTS) |
| **Git** | any recent | `git --version` | https://git-scm.com (on Windows it also gives you **Git Bash**) |
| Docker Desktop | optional | `docker --version` | Only for the Docker route (§9) or a real Kafka broker |

**Machine:** 8 GB RAM recommended, ~5 GB free disk (Python packages incl. PyTorch CPU, two small AI models, Node packages). No GPU needed.
**Internet:** needed on the first run (Python/npm packages, ~200 MB of models from Hugging Face). After that the app runs offline, except for the optional LLM.

**Accounts / keys (optional, can be added later - §8):**
- **OpenAI gateway learner key** (from the course) for LLM-written answers with gpt-4o-mini, and optionally a free **OpenRouter** key as a second LLM. Without any key ResolveX still answers every question with cited, documented fixes via its ML fallback, and **Rex does not need an LLM at all**.
- **LangSmith API key** (free) for tracing - purely optional.

> **Windows users:** the commands below are for **PowerShell**. Linux/macOS equivalents are given after each block. If PowerShell refuses to run scripts ("running scripts is disabled on this system"), use the `powershell -ExecutionPolicy Bypass -File …` form shown, or allow scripts for your user once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

---

## 2. Get the code
```bash
git clone https://github.com/joel2995/AI-Powered-Incident-Knowledge-Base-Assistant.git
```
```bash
cd AI-Powered-Incident-Knowledge-Base-Assistant/ai-powered-incident-knowledge-base-assistant
```
All further commands run from this folder (the **project root**: it contains `app/`, `web/`, `requirements.txt`).

The repository already contains the data: `data/raw/` (the provided seed file and the 46,606-ticket ServiceNow export) and `data/processed/` (the cleaned 1,000-incident knowledge base and the evaluation queries). Nothing else needs downloading by hand.

---

## 3. Option A - automatic setup (recommended)
One script does all of §4 for you: virtual environment, Python packages, `.env` files, data pipeline, search index, model training and web packages.

**Windows (PowerShell):**
```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```
**Linux / macOS / Git Bash:**
```bash
bash scripts/setup.sh
```
**Expect** (10-25 min): `==> Installing Python dependencies` … `==> Data engineering …` … `==> Building search indexes` … `==> Training triage / prediction models` … `==> Installing web dependencies` … **`==> Setup complete.`**

Then continue with **§5 Start the application**. (Want the LLM? Add your key first - §8.)

---

## 4. Option B - manual setup, step by step
Use this if you want to see each stage, or if the automatic script stopped with an error.

### 4.1 Python virtual environment
```bash
python -m venv .venv
```
```bash
.venv\Scripts\Activate.ps1
```
Linux/macOS: `source .venv/bin/activate` · Git Bash: `source .venv/Scripts/activate`.
Your prompt now starts with `(.venv)`. **Keep it activated** in every terminal where you run Python commands.

### 4.2 Python packages (~5-10 min, downloads ~2 GB incl. PyTorch CPU)
```bash
python -m pip install --upgrade pip
```
```bash
pip install -r requirements.txt
```
Check:
```bash
python -c "import fastapi, sqlalchemy, alembic, chromadb, sentence_transformers, rank_bm25, langgraph; print('ok')"
```
**Expect:** `ok`.

### 4.3 Configuration files
```bash
copy .env.example .env
```
```bash
copy web\.env.local.example web\.env.local
```
Linux/macOS: `cp .env.example .env` and `cp web/.env.local.example web/.env.local`.

The defaults work as they are. The important settings in `.env`:

| Variable | Default | Change it? |
|---|---|---|
| `LLM_GATEWAY_API_KEY` | empty | Your learner key for the course OpenAI gateway (gpt-4o-mini) - the first LLM tried (§8.1). **Never commit `.env`** - it is git-ignored |
| `OPENROUTER_API_KEY` | empty | Optional second LLM (free OpenRouter models), used only if the gateway fails (§8.2) |
| `DEMO_ADMIN_PASSWORD` / `DEMO_ENGINEER_PASSWORD` | see `.env.example` | Choose your own before the first start; they are used only when the demo accounts are first created |
| `SERVICE_API_KEY` | `dev-key` | Change outside local development (used by scripts, MCP server, CI) |
| `DATABASE_URL` | empty = `sqlite:///storage/workspace.db` | Leave empty. Any SQLAlchemy URL works (e.g. Postgres) |
| `EVENT_BUS` | `file` | Leave `file` (local event log). `kafka` needs a broker (§9) |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | `false` / empty | Optional tracing (§8) |

`web/.env.local` only contains `API_URL=http://localhost:8000` (where the web server finds the API). No secrets go into the frontend.

### 4.4 Data engineering: clean the real ServiceNow export (~10 s)
```bash
python -m pipelines.itsm_etl
```
**Expect:** JSON ending with `"quality_gates_failed": []`. It creates `storage/warehouse.db` and `reports/data_quality_itsm.md`.

### 4.5 Build the search index (~2-4 min; downloads 2 small AI models the first time)
```bash
python scripts/build_index.py
```
**Expect:** `"rows": 1000`, `"rejected_rows": 0`, `"chroma": true`. Creates `storage/index/` (BM25 + ChromaDB vectors).

### 4.6 Train the ML models (~6-8 min)
```bash
python scripts/train_models.py
```
Trains triage (category, priority, team), resolution time, SLA risk and the **ML answer selector** (the fallback that answers when no LLM is available). **Expect:** a metrics JSON with a `run_id`; files in `storage/models/`. Rex's own intent model trains itself in under a second on first use.

### 4.7 Warehouse analytics (optional, ~5 s)
```bash
python -m pipelines.analytics
```
Refreshes the *Real-ticket analytics* section of the Insights page.

### 4.8 Web app packages (~1-3 min)
```bash
cd web
```
```bash
npm install
```
```bash
cd ..
```

---

## 5. Start the application

### 5.1 One command (Windows)
```bash
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
It opens two windows (API, then web) and waits until the API is healthy. Linux/macOS: `bash scripts/start.sh` (stop with `bash scripts/stop.sh`).

### 5.2 Or by hand, in two terminals
**Terminal 1 - API** (project root, venv activated):
```bash
uvicorn app.main:app --port 8000
```
Wait for `Application startup complete` (~30 s: models load into memory).

**Terminal 2 - web app:**
```bash
cd web
```
```bash
npm run dev
```
Wait for `Ready`, then open **http://localhost:3100**.

**What happens on the very first start:** the API creates the operational database `storage/workspace.db` (11 tables via the SQLAlchemy ORM, Alembic revision stamped) and the four demo accounts. Nothing to do by hand.

---

## 6. First sign-in and a 2-minute tour

| Account | Role | Password |
|---|---|---|
| `l1.engineer`, `l2.engineer`, `l3.engineer` | IT-support engineer (tier L1 / L2 / L3) | `DEMO_ENGINEER_PASSWORD` from your `.env` |
| `admin` | Knowledge-base admin | `DEMO_ADMIN_PASSWORD` from your `.env` |

1. Sign in as **`l1.engineer`** → you land on **Ask**. Click the sample chip **Records freeze** → the Resolve page shows similar past incidents and a step-by-step fix where **every step cites an `INC-…` incident**.
2. Click the small round **robot button** (bottom-right) → **Rex**. Type `Users say the app freezes when they save records` → Rex shows the likely causes, asks *Did it start right after a change?*, then guides the fix one step at a time.
3. Sign out, sign in as **`admin`** → **Overview**, **Knowledge base** (approval queue), **Evaluation** (quality scorecard), **System** (health of every component).

The full feature-by-feature checklist is [TESTING_GUIDE.md](TESTING_GUIDE.md).

---

## 7. Verify the installation

| # | Check | How | Expected |
|---|---|---|---|
| 1 | API alive | Open http://localhost:8000/health | `{"status":"ok"}` |
| 2 | Engine ready | Open http://localhost:8000/ready | `"incidents": 1000`, `"reranker": true`, `"models_loaded": true` |
| 3 | End-to-end smoke test | Git Bash: `bash scripts/smoke_test.sh` | **11 passed, 0 failed** (creates one test ticket) |
| 4 | LLM status | `python scripts/check_llm.py` | Per-model OK/FAIL table; `fallback_level=1` = gateway answered, `2` = OpenRouter, `3` = ML fallback (no key reachable) |
| 5 | Database | `alembic current` | `0001 (head)` |
| 6 | Automated tests (optional, 6-8 min) | `pytest` | **103 passed** (uses a temporary database and a fake LLM) |
| 7 | Evaluation (optional, ~5 min) | `$env:LLM_MODE="offline"; python -m app.evaluation.run_eval --gate; Remove-Item Env:LLM_MODE` | `Scorecard: 11/11 quality gates passed` |

Linux/macOS for #7: `LLM_MODE=offline python -m app.evaluation.run_eval --gate`.

---

## 8. Add API keys (any time)

The LLM chain is: **OpenAI gateway (gpt-4o-mini) → OpenRouter free models → ML answer selector**. Each part is optional; missing parts are skipped.

### 8.1 OpenAI gateway (level 1, recommended)
1. Validate your learner key on https://keygateway1.arshnivlabs.com (*Learner Access → Validate Key*).
2. In `.env`: `LLM_GATEWAY_API_KEY=…` (paste the key, no quotes, no spaces). `LLM_GATEWAY_URL` is already set.
3. **Restart the API** (Ctrl + C in Terminal 1, then start it again).
4. Check: `python scripts/check_llm.py` → `primary gateway:gpt-4o-mini OK` and `fallback_level=1`. In the app: *Admin → System → Test LLM chain*.

The gateway serves gpt-4o-mini, answers in a few seconds and allows up to 500 output tokens per call (ResolveX respects this automatically).

### 8.2 OpenRouter (optional level 2)
1. Create a free account at https://openrouter.ai and open https://openrouter.ai/keys → **Create key**.
2. In `.env`: `OPENROUTER_API_KEY=sk-or-v1-…`, then restart the API.

Used only when the gateway fails. Free models allow about 50 requests/day without credits and take 10-40 s per answer. When no LLM answers, the ML fallback answers - nothing breaks.

### 8.3 LangSmith (optional tracing)
Free account at https://smith.langchain.com → *Settings → API keys*. In `.env`: `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY=…`; restart the API. Traces appear in the project `incident-kb-assistant` (inputs are masked before upload).

---

## 9. Optional: Docker and Kafka

**Everything in Docker** (Docker Desktop running; stop the local servers first - same ports):
```bash
docker compose up --build -d
```
The first build takes ~10-15 min (it runs the ETL, builds the index and trains the models inside the image). `docker compose ps` should show `kafka`, `api`, `stream-consumer`, `web` (healthy). Open http://localhost:3100. Stop with `docker compose down` (`-v` also deletes the data volumes).

**Only a Kafka broker, app running locally:** `docker compose up -d kafka`, set `EVENT_BUS=kafka` in `.env`, restart the API, and run a consumer: `python -m app.streaming.consumers --follow`. Kafka UI: `docker compose --profile streaming up -d kafka-ui` → http://localhost:8080.

---

## 10. Everyday use, updates and reset

| Task | Command |
|---|---|
| Start | `scripts\start.ps1` (or the two terminals of §5.2) |
| Stop | Ctrl + C in both terminals (Linux/macOS: `bash scripts/stop.sh`) |
| After editing `.env` | Restart the API |
| Update to a newer version | `git pull` → `pip install -r requirements.txt` → `alembic upgrade head` → `cd web; npm install` → restart |
| Data or KB file changed | `python scripts/build_index.py` (and `python scripts/train_models.py`) |
| Articles approved in the app | Nothing - they are re-indexed automatically in seconds |
| Reset to a clean demo | Stop the API → `Remove-Item storage\workspace.db*, data\processed\kb_additions.csv` → `python scripts/build_index.py` → start (demo accounts are recreated) |

**Makefile shortcuts** (Git Bash / WSL / Linux with GNU make): `make install`, `make etl index train`, `make api`, `make web`, `make test`, `make eval`, `make llm-check`, `make lint`, `make docs`.

---

## 11. What setup created
| Path | Contents | Safe to delete? |
|---|---|---|
| `.venv/` | Python virtual environment | Yes (re-run §4.1-4.2) |
| `.env`, `web/.env.local` | Your configuration and keys | Keep (git-ignored) |
| `storage/workspace.db` | Users, tickets, audit, KB approvals, **Rex conversations**, query log, feedback | Only to reset (§10) |
| `storage/warehouse.db` | Cleaned ServiceNow data + analytics tables | Yes (re-run §4.4) |
| `storage/index/` | BM25 + ChromaDB search index | Yes (re-run §4.5) |
| `storage/models/` | Trained ML models, model registry | Yes (re-run §4.6) |
| `storage/events/`, `storage/logs/` | Local event log (Kafka fallback), API logs | Yes |
| `web/node_modules/`, `web/.next/` | Web packages and build cache | Yes (re-run §4.8) |

---

## 12. Troubleshooting

| Problem | Fix |
|---|---|
| `python` not found / wrong version | Reinstall Python 3.10-3.12 with "Add to PATH"; on Windows try `py -3.11 -m venv .venv` |
| "running scripts is disabled on this system" | Use `powershell -ExecutionPolicy Bypass -File …`, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once |
| `ModuleNotFoundError` | The venv is not activated in this terminal (§4.1) |
| `pip install` fails building a package | Upgrade pip (§4.2); make sure you use 64-bit Python 3.10-3.12 |
| `CERTIFICATE_VERIFY_FAILED` (corporate network / proxy) | The `truststore` package uses the Windows certificate store automatically - make sure the venv is active; otherwise ask IT for the proxy CA |
| Model download slow or blocked (Hugging Face) | Retry on another network; the models are cached in your user profile after the first download |
| `.env.example` missing after clone | Pull the latest version (it is tracked); or create `.env` from the table in §4.3 |
| `address already in use` (8000 / 3100) | Another program uses the port. API: `uvicorn app.main:app --port 8001` + `API_URL=http://localhost:8001` in `web/.env.local`. Web: `npx next dev -p 3200` |
| Web shows "Cannot reach the API" | Start the API first (Terminal 1) and wait for `Application startup complete` |
| Demo password rejected | Passwords apply only when accounts are first created. Reset as admin in *Users & roles*, or reset the database (§10) |
| Answers say "LLM unavailable - ML answer selector" | No key reachable (gateway key wrong / rate-limited, OpenRouter quota used up). `python scripts/check_llm.py` tells you which (§8). The answers are still correct and cited |
| Gateway row FAIL 401/403 | The learner key is wrong or inactive - validate it on the gateway page and fix `LLM_GATEWAY_API_KEY` |
| Answers are slow (10-40 s) | Normal for free LLMs; repeated questions are cached. Rex and search are instant |
| `alembic` reports the database is behind | `alembic upgrade head` |
| Rex button not visible | It is the small round robot at the bottom-right (hidden while the panel is open); hard-refresh the browser |

Still stuck? Check the API terminal or `storage/logs/api.log`: every request has a `request_id` that matches the `X-Request-ID` response header.
