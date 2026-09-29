# Feedback, Agents, MCP, LangGraph and LangChain: what they are and why they're here

## 1. The feedback loop (Task 4: "a feedback mechanism should support continuous improvement")

| Feedback | Who gives it / where | Stored | Used for |
|---|---|---|---|
| 👍 Helpful / 👎 Not relevant (per result) | Engineer, Resolve page | `storage/feedback.db` → `feedback` | **Ranking boost**: vote = 2·(up+1)/(up+down+2) − 1, weight 0.1 (Bayesian-smoothed, so a few votes can't dominate) |
| ✅ "Correct one" | Engineer, Resolve page | same | Counts as 2 up-votes for that incident |
| "Did the fix work?" yes / partly / no | Engineer, Resolve page; **automatically when a ticket is resolved** | same | **Fix-accuracy adjustment** per root cause (±0.15): yes = +1, partly = +0.3, no = −1 |
| Every question asked (confidence, in-scope, model, fallback level, latency) | Automatic | `query_log` | **Knowledge gaps** (confidence < 0.5 or down-voted) → AI-drafted articles; admin dashboards (Overview, Feedback) |
| Proposed articles | Engineers (resolve form or Propose-article page) | `storage/workspace.db` → `kb_candidates` | **Knowledge growth**: curator agent → admin approval → published + re-indexed within seconds |

The loop: **ask → answer → rate / report outcome → better ranking and fix-accuracy → gaps drafted into new articles → admin approves → the KB grows.**

## 2. The agents (Task 3: "L1-L3 handoff, A2A communication")

| Agent | Role | Called by (graph node) |
|---|---|---|
| `incident-commander` | Orchestrator; its A2A card exposes `run_workflow` | LangGraph entry |
| `triage-agent` | Category, ITIL priority, team, tier, SLA risk, ETA | `triage` |
| `knowledge-agent` | Hybrid search + grounded, cited resolution | `resolve` |
| `validator-agent` | LLM-as-judge + rule checks (citations, unsafe commands) | `validate` (only when an LLM is on) |
| `rca-agent` | Root-cause distribution + 5-Whys + problem-record draft | `rca`; also on every ticket escalation |
| `l1-agent` | L1 policy: resolve or hand off (fix failed, low fix accuracy, P1/P2, routed tier, security) | `l1_decide` |
| `l2-agent` | L2 policy: resolve or hand off (uncertain RCA, P1, routed to L3, recurring cause) | `l2_decide` |
| `l3-agent` | ITIL problem record + change request | `l3_problem_record` |
| `knowledge-curator` | Reviews every proposed KB article: near-duplicate (doc cosine ≥ 0.86), completeness, PII → recommendation | On every proposal |

**A2A** (Agent-to-Agent protocol): each agent publishes an **Agent Card** (`/.well-known/agent.json`, `/a2a/agents`). Agents exchange **JSON-RPC 2.0 `tasks/send`** messages (Message → Parts → Task → Artifacts). The same agents are reachable over HTTP at `/a2a/{agent}`. Every message is recorded in the trace shown in the UI.

## 3. LangGraph: orchestration of the workflow
`app/agents/graph.py` compiles the L1 → L2 → L3 workflow as a **LangGraph `StateGraph`**:
```
START → retrieve_evidence → triage → resolve → [validate] → l1_decide ─resolved→ END
                                                              └handoff→ rca → l2_decide ─resolved→ END
                                                                                 └handoff→ l3_problem_record → END
```
- **Typed shared state** (`IncidentState`) flows between nodes; list channels such as the A2A trace are append-only.
- **Conditional edges** encode the handoff policy (`l1_decide → rca | END`, `l2_decide → l3_problem_record | END`, `resolve → validate | l1_decide`).
- A **checkpointer** (`InMemorySaver`) saves the state after each step (one thread per session). The UI shows the checkpoint count.
- **Division of labour:** LangGraph owns the *control flow*; the agents do the *work* over A2A.
- `AGENT_ENGINE=native` switches back to the plain-Python orchestrator. Tests prove both make identical decisions.
- `GET /api/v1/agents/graph` returns the nodes, edges and Mermaid source. The UI's *Escalate (L1 → L3) → LangGraph* tab visualises the run.

## 4. LangChain: the knowledge base as standard components
`app/integrations/langchain_adapter.py`:
- **`IncidentKBRetriever(BaseRetriever)`** wraps our tuned hybrid search (BM25 + bge + RRF + reranker + expansion) as a LangChain retriever that returns `Document`s with metadata. It is used live by the graph's `retrieve_evidence` node.
- **`langchain_tools(engine)`** exposes `search_incidents`, `resolve_incident` and `triage_ticket` as LangChain `StructuredTool`s. Any LangChain or LangGraph tool-calling agent can use the KB.

## 5. MCP: the knowledge base inside AI assistants
`mcp_server/server.py` implements the **Model Context Protocol** (JSON-RPC 2.0 over stdio: `initialize`, `tools/list`, `tools/call`). It is a thin client of the REST API, so it needs no models of its own.

| Tool | Does |
|---|---|
| `search_incidents` | Hybrid search |
| `resolve_incident` | Grounded, cited fix |
| `triage_ticket` | Category, priority, team, SLA risk, ETA |
| `root_cause_analysis` | Hypotheses + problem record |
| `create_ticket` | Opens an auto-triaged ticket |
| `get_incident` | Full incident record |

**Use:** an engineer working in Claude Desktop, Cursor or VS Code can say *"search the incident KB for database deadlocks"* or *"open a ticket for this"*, and the assistant calls these tools. The config is in RUN_GUIDE §7.

**LangChain tools vs MCP:** the same capabilities for two ecosystems. LangChain tools serve Python agents in-process; MCP serves any external AI client over a standard protocol.
