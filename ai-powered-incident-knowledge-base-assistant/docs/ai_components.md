# AI components: LLM gateway and ML fallback, agents, LangGraph, LangChain, LangSmith, MCP, Copilot, feedback

## 1. Answer generation and the fallback chain
Enterprise LLM systems degrade gracefully in two stages. First they try **several LLM providers/models**; when every model is down, they fall back to a **non-generative** answer built from trusted data. This project does both:

| Level | What answers | Why |
|---|---|---|
| **L0** | Response cache (same prompt + model) | Instant repeat answers; saves quota |
| **L1** | OpenRouter with native routing across up to 3 free models in one request, retried on 5xx/timeouts | Provider-side failover |
| **L2** | App-side loop over the remaining models, one by one; circuit breaker (3 failures → 60 s open); 75 s total budget | Covers routing/provider errors and rate limits |
| **L3** | **ML answer selector** (`app/services/answer_selector.py`) | No LLM reachable, over budget, quota exhausted, or `LLM_MODE=offline` |

**The ML answer selector (level 3).**
- **What it does:** it groups the retrieved incidents by root cause, and a gradient-boosting classifier scores each candidate cause. The documented fix of the winning cause is served with its `INC-…` citations. Nothing is generated, so nothing can be invented.
- **Features:** evidence share, consensus, best rank, reranker logit, dense similarity, BM25 rank, and the cause's historical success, SLA rate, reopen rate and frequency.
- **Training:** self-supervised from the KB (799 queries). Each incident's symptoms or error message is a query, and its own record is removed *before* the production diversity cap, which prevents label leakage.
- **Model selection:** grouped 5-fold CV. The results on exact root-cause selection:

  | Method | Selection accuracy |
  |---|---|
  | Gradient boosting (selected) | **0.727** |
  | Logistic regression | 0.676 |
  | Hand-written rule it replaced | 0.582 |

- **Unseen hand-written questions:** a fix from the correct failure pattern **98.3%** of the time, against **89.7%** for the rule (`reports/eval_report.md` §5).
- **Why ML and not "another LLM" at L3:** L1-L2 already cover model and provider failover. The last resort must work when *no* LLM works (quota, outage, network). A small trained model is instant, free, deterministic and grounded by construction.

**Is the LLM working?** Run `python scripts/check_llm.py`, or use Admin → System → **Test LLM chain**. Either one:
- probes every model directly with a tiny JSON task (OK/FAIL, latency, error);
- sends one real question through the full pipeline and shows which **fallback level** answered;
- explains common failures in plain words: daily free quota used up (`429 free-models-per-day`), an invalid key (`401`), or a removed model (`404`).

Every answer also reports `llm_meta.model_used` and `llm_meta.fallback_level`.

## 2. Agents and A2A (Task 3: L1-L3 handoff)
| Agent | Role | LangGraph node |
|---|---|---|
| `incident-commander` | Orchestrator; its Agent Card exposes `run_workflow` | entry |
| `triage-agent` | Category, ITIL priority, team, tier, SLA risk, time to fix | `triage` |
| `knowledge-agent` | Hybrid search + grounded, cited resolution | `resolve` |
| `validator-agent` | Rule checks + LLM-as-judge | `validate` (when an LLM is on) |
| `rca-agent` | Root-cause distribution + 5-Whys + problem-record draft | `rca`; also on every ticket escalation |
| `l1-agent` / `l2-agent` | Deterministic handoff policies | `l1_decide` / `l2_decide` |
| `l3-agent` | ITIL problem record + change request | `l3_problem_record` |
| `knowledge-curator` | Reviews proposed articles: duplicates, completeness, PII, secrets, planted instructions | on every proposal |

Agents publish **Agent Cards** (`/.well-known/agent.json`, `/a2a/agents`) and exchange **JSON-RPC 2.0 `tasks/send`** messages; every message is traced.

## 3. LangGraph
- **L1 → L3 workflow** (`app/agents/graph.py`):
  - `START → retrieve_evidence → triage → resolve → [validate] → l1_decide ─resolved→ END`;
  - l1_decide on handoff → `rca → l2_decide`, which either resolves → END or hands off → `l3_problem_record → END`.
  - It has typed shared state, conditional edges for the handoff policy and an `InMemorySaver` checkpointer. The *Escalate (L1 → L3) → LangGraph* tab shows ran/skipped steps.
  - `AGENT_ENGINE=native` switches to the plain-Python orchestrator; tests prove both make the same decisions.
- **Copilot dialogue** (`app/assistant/copilot.py`): a second graph, `guard → understand → {one node per topic}`, with per-user conversation memory (section 7).

## 4. LangChain
- `IncidentKBRetriever(BaseRetriever)` wraps the tuned hybrid search and returns `Document`s. It is used by the graph's `retrieve_evidence` node.
- `langchain_tools(engine)` exposes `search_incidents`, `resolve_incident` and `triage_ticket` as `StructuredTool`s for any LangChain/LangGraph agent.

## 5. LangSmith: tracing, feedback, evaluation
- **Tracing** is enabled with `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`. Each question produces one trace:
  - `resolve` (chain) → `hybrid_retrieval` (retriever, per-hit scores) → `triage` (tool) → `openrouter_completion` (llm: the model actually used, fallback level, tokens);
  - the LangGraph workflow and `copilot_chat` are traced too.
  - Inputs and outputs are masked by the guardrails before upload.
- **Feedback:** 👍/👎 and "did the fix work?" are attached to the answer's trace (the trace id is kept in the query log).
- **Evaluation:** `python -m app.evaluation.langsmith_eval` uploads the 64 evaluation queries as a dataset and runs the pipeline as an experiment (Hit@1, Hit@5, correct refusal). Variants can be compared side by side.
- **Without a key** everything is a no-op; Admin → System shows the status.

## 6. MCP server
`mcp_server/server.py` implements the Model Context Protocol (JSON-RPC 2.0 over stdio: `initialize`, `tools/list`, `tools/call`) as a thin client of the REST API. Its tools are `search_incidents`, `resolve_incident`, `triage_ticket`, `root_cause_analysis`, `create_ticket` and `get_incident`. An engineer in Claude Desktop, Cursor or VS Code can say *"search the incident KB for database deadlocks"* and the assistant calls these tools. Setup is in RUN_GUIDE §7.

## 7. Incident Copilot (chat assistant)
Where it lives: a floating **Copilot** button on every page, for engineers and admins. It works like an enterprise virtual agent (e.g. ServiceNow Virtual Agent):
1. **Guard:** the input guardrails refuse injection attempts and mask secrets and personal data.
2. **Understand:** an **ML intent classifier** (TF-IDF word + character n-grams → logistic regression; 12 intents, ~190 training phrasings) reaches **96.7%** on 30 held-out phrasings. Slot filling extracts ticket numbers, and conversation memory resolves follow-ups ("is *it* breached?" → the last ticket). Low-confidence messages fall back to the in-app guide, then to the retriever's calibrated out-of-scope gate.
3. **Act:** deterministic tools over live data. They return facts from the system, never generated text:

| Topic | Engineer | Admin |
|---|---|---|
| Describe a problem → root cause + cited steps + triage (ML fallback, instant) + link to the full AI answer | ✓ | ✓ |
| Ticket status (owner, tier, SLA left, latest activity) · my queue · SLA risk | ✓ (own) | ✓ (all) |
| Knowledge proposals | own status | review queue |
| KB statistics · how-to guide for every page | ✓ | ✓ |
| System health (components, LLM chain, Kafka, LangSmith) · stream alerts · quality metrics | refused | ✓ |

Memory is per user and per conversation (`thread_id`); users never share it. Each turn is published as a `query.assistant` event and traced in LangSmith.

## 8. Feedback loop (Task 4: continuous improvement)
| Signal | Stored | Used for |
|---|---|---|
| 👍 / 👎 / *Correct one* | `feedback` | Bounded ranking boost (Bayesian-smoothed) |
| "Did the fix work?" (also recorded automatically when a ticket is resolved) | `feedback` | ±0.15 fix-accuracy adjustment per root cause |
| Every question (confidence, model, fallback level, latency) | `query_log` | Knowledge gaps → AI-drafted articles; dashboards |
| Proposed articles | `kb_candidates` | Curator agent → admin approval → published + re-indexed in seconds |
