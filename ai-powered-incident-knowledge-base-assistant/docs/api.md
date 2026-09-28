# API Reference

Interactive OpenAPI docs: `http://localhost:8000/docs`. Every `/api/v1/*` and `/a2a/*` call needs the header `X-API-Key: <SERVICE_API_KEY>` (default `dev-key`). Requests are rate limited (60/min per key by default). Every response carries an `X-Request-ID` header.

| Method | Path | Body / params | Returns |
|---|---|---|---|
| GET | `/health` | – | Liveness |
| GET | `/ready` | – | Engine status: embedding model, vector backend, reranker, LLM mode, models loaded |
| GET | `/metrics` | – | Prometheus metrics |
| POST | `/api/v1/search` | `{query, filters, top_k, options}` | Ranked incidents with score breakdown, confidence, in_scope, applied filters, stage latency |
| POST | `/api/v1/resolve` | search body + `include_triage`, `validate_with_llm` | Results + resolution (summary, steps with citations, root causes, workaround, escalate) + validation + fix accuracy + triage + `llm_meta` + `query_log_id` |
| POST | `/api/v1/triage` | `{text, environment, region, ci_type, contact_type}` | Category (top 3), group, impact/urgency/priority, tier, SLA target and breach risk, ETA P50/P90, escalation reasons |
| POST | `/api/v1/agents/run` | `{text, environment, l1_attempt_failed, filters}` | Timeline, final tier, triage, resolution, L1/L2/L3 decisions, RCA, handoff packet, A2A trace |
| POST | `/api/v1/rca` | `{text, filters, top_n}` | Root-cause distribution, hypotheses (why-chain, evidence, checks), problem-record draft |
| POST | `/api/v1/feedback` | `{query, query_log_id, incident_id, rating: up/down, fix_worked: yes/partly/no, correct_incident_id, comment}` | Feedback id |
| GET | `/api/v1/feedback/summary` | – | Usage stats, recent feedback, knowledge gaps, KB drafts |
| POST | `/api/v1/knowledge-gaps/draft?query=` | – | LLM (or template) KB article draft, stored for review |
| GET | `/api/v1/incidents/{id}` | – | Full incident record |
| GET | `/api/v1/stats` | – | KB analytics + model metrics |
| GET | `/api/v1/insights/emerging` | `window_hours, min_size, similarity` | Clusters of similar recent incidents vs baseline (major-incident suspicion) |
| GET | `/.well-known/agent.json` | – | Orchestrator A2A Agent Card (no auth) |
| GET | `/a2a/agents` | – | All agent cards |
| POST | `/a2a/{agent}` | JSON-RPC 2.0 `tasks/send` | A2A Task with status and artifacts |
| POST | `/admin/reindex?force=` | – | Rebuild indexes (incremental) and reload |

## Filters object
```json
{"category": ["Database"], "subcategory": null, "priority": ["P1", "P2"], "environment": ["Production"],
 "region": ["Mumbai-Cloud"], "ci_type": ["db_server"], "support_tier": ["L2"], "assignment_group": null,
 "made_sla": false, "opened_from": "2026-01-01T00:00:00", "opened_to": null}
```
## Options object
```json
{"use_bm25": true, "use_dense": true, "use_rerank": true, "use_feedback": true, "diversify": true, "auto_filters": true}
```

## A2A example
```bash
curl -X POST http://localhost:8000/a2a/triage-agent -H "X-API-Key: dev-key" -H "Content-Type: application/json" -d "{\"jsonrpc\":\"2.0\",\"id\":\"1\",\"method\":\"tasks/send\",\"params\":{\"skill\":\"triage\",\"message\":{\"role\":\"user\",\"parts\":[{\"type\":\"data\",\"data\":{\"text\":\"VPN denies users working from home\"}}]}}}"
```

## Error codes
401 missing/invalid API key · 404 unknown incident/agent · 422 validation error (empty or too-long query, bad filter values) · 429 rate limit · 500 unexpected (the body includes `request_id`). LLM failures never produce a 5xx; they degrade to the extractive answer, which is visible in `llm_meta.mode` and `fallback_level`.
