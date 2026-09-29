# API reference

Interactive OpenAPI docs are at `http://localhost:8000/docs`.

**Authentication** (every call below except `/health`, `/ready`, `/metrics`, `/auth/login` and the public Agent Card):
- `Authorization: Bearer <token>`, where the token comes from `POST /auth/login`. The web app sends this for you.
- Or `X-API-Key: <SERVICE_API_KEY>` for machine-to-machine clients (scripts, MCP, CI). This key acts as an admin.

**Other conventions:**
- Calls are rate limited, 60 per minute per client by default.
- Every response carries an `X-Request-ID` header.
- LLM failures never produce a 5xx error; they degrade to the ML fallback, visible in `llm_meta.fallback_level`.

## Knowledge and answers (`/api/v1`)
| Method | Path | Body / params | Returns |
|---|---|---|---|
| POST | `/api/v1/search` | `{query, filters, top_k, options}` | Ranked incidents with score breakdown, confidence, in-scope flag, applied filters |
| POST | `/api/v1/resolve` | search body + `include_triage`, `validate_with_llm` | Results + resolution (summary, cited steps, root causes, workaround, escalate) + validation + fix accuracy + triage + guardrails + `llm_meta` + `trace_id` |
| POST | `/api/v1/triage` | `{text, environment, region, ci_type, contact_type}` | Category (top 3), team, impact/urgency/priority, tier, SLA target + breach risk, ETA P50/P90, escalation reasons |
| POST | `/api/v1/agents/run` | `{text, environment, l1_attempt_failed, filters}` | L1→L3 LangGraph workflow: timeline, decisions, RCA, handoff packet, A2A trace, graph path + checkpoints |
| GET | `/api/v1/agents/graph` | – | LangGraph nodes, conditional edges, Mermaid source |
| POST | `/api/v1/rca` | `{text, filters, top_n}` | Root-cause distribution, 5-Whys hypotheses, problem-record draft |
| POST | `/api/v1/feedback` | `{query, query_log_id, incident_id, rating, fix_worked, correct_incident_id, comment}` | Feedback id (also attached to the LangSmith trace) |
| GET | `/api/v1/incidents/{id}` | – | Full incident record |
| GET | `/api/v1/stats` | – | KB analytics + model metrics |
| GET | `/api/v1/insights/emerging` | `window_hours, min_size, similarity` | Clusters of similar recent incidents (major-incident suspicion) |
| GET | `/api/v1/insights/analytics` | – | Warehouse analytics over 46,606 real tickets + query performance + ML model (from `pipelines/analytics.py`) |
| GET | `/api/v1/feedback/summary` | admin | Usage stats, recent feedback, knowledge gaps, drafts |
| POST | `/api/v1/knowledge-gaps/draft?query=` | admin | AI-drafted KB article for review |
| GET | `/api/v1/evaluation` | admin | Latest `reports/eval_results.json` (incl. scorecard) |

## Rex troubleshooter (`/api/v1/rex`, signed-in users)
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/v1/rex/conversations` | `{message?}` | New conversation view (below); with a message Rex diagnoses immediately |
| GET | `/api/v1/rex/conversations` | – | The caller's recent conversations |
| GET | `/api/v1/rex/conversations/{id}` | – | Conversation view (owner, admin, or anyone working its ticket) |
| POST | `/api/v1/rex/conversations/{id}/turn` | `{text?, action?, value?}`; `action` ∈ `answer, worked, failed, skip, escalate, resolve_ticket, article, problem_record, summary, restart` | Updated view |
| GET | `/api/v1/rex/tickets/{ticket_id}` | – | The ticket's conversation (created if missing) with a tier-aware catch-up for the caller |
| GET | `/api/v1/rex/gaps` | admin | Unresolved / stuck conversations (knowledge gaps) |

**Conversation view:** `{id, ticket_id, ticket_number, status (diagnosing|guiding|resolved|escalated|stuck), problem, facts, triage, candidates [{cause, prob, eliminated, steps}], current {cause, step, total, text, cites}, tried [{text, result, who, tier}], messages [{sender, author, tier, text (markdown), meta {quick, actions}}]}`.

## Auth, tickets and knowledge
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/login` | `{username, password}` → JWT (throttled after repeated failures) |
| GET | `/auth/me` | Current user (role, tier) |
| POST / GET | `/api/v1/tickets` | Create (auto-triaged, duplicate-checked, fix attached) / list (`scope=mine\|queue\|all`, `status=`) |
| GET | `/api/v1/tickets/stats`, `/api/v1/tickets/{id}` | Queue statistics / ticket with activity |
| POST | `/api/v1/tickets/{id}/comment \| status \| assign \| claim` | Work the ticket |
| POST | `/api/v1/tickets/{id}/escalate` | `{reason}` → next tier, least-busy engineer, handoff packet (RCA at L2, problem record at L3) |
| POST | `/api/v1/tickets/{id}/resolve` | Resolution notes, root cause, steps, `fix_worked`, `propose_to_kb` |
| POST / GET | `/api/v1/kb/proposals`, `/api/v1/kb/proposals/mine` | Propose an article (curator-reviewed) / my proposals |

## Admin (`/api/v1/admin`, admin role)
| Method | Path | Purpose |
|---|---|---|
| GET | `/overview` | KPIs, items needing attention, recent activity |
| GET / POST / PATCH | `/users`, `/users/{username}` | Manage users, roles, tiers, activation |
| GET | `/audit` | Audit log |
| GET / POST | `/kb/candidates`, `/kb/candidates/{id}/approve`, `/kb/candidates/{id}/reject` | Approval queue |
| POST | `/kb/articles`, `/kb/drafts/promote` | Publish directly / promote an AI draft to the queue |
| POST / GET | `/reindex` | Start / status of a re-index |
| POST | `/llm/check` | **Live test of every model in the fallback chain + one end-to-end answer** (which level answered, diagnosis hint) |
| GET | `/streaming` | Event bus status, consumer-group lag, alert counts, latest alerts |
| GET | `/system` | Component health, non-secret config, guardrail counters, LangSmith + event-bus status |

## A2A and ops
| Method | Path | Notes |
|---|---|---|
| GET | `/.well-known/agent.json` | Orchestrator Agent Card (public) |
| GET | `/a2a/agents` | All Agent Cards |
| POST | `/a2a/{agent}` | JSON-RPC 2.0 `tasks/send` |
| GET | `/health`, `/ready`, `/metrics` | Liveness, readiness (components), Prometheus metrics |

## Filters and options
```json
{"category": ["Database"], "priority": ["P1", "P2"], "environment": ["Production"], "region": ["Mumbai-Cloud"],
 "ci_type": ["db_server"], "support_tier": ["L2"], "made_sla": false, "opened_from": "2026-01-01T00:00:00"}
```
```json
{"use_bm25": true, "use_dense": true, "use_rerank": true, "use_feedback": true, "diversify": true, "auto_filters": true, "expand": true}
```

## Error codes
| Code | Meaning |
|---|---|
| 400 | Refused by the input guardrail (triage / rca / agents) |
| 401 | Not signed in / bad key |
| 403 | Wrong role |
| 404 | Not found |
| 422 | Validation error |
| 429 | Rate limit |
| 500 | Unexpected error; the body includes the `request_id` |
