# Design Document: Decisions and Trade-offs

This document explains **why** the system is built the way it is. It is the companion to the architecture diagram (`docs/architecture.pdf`). Measured numbers come from `reports/eval_report.md`.

## 1. Goals and constraints
| Goal | Design response |
|---|---|
| Engineers type vague, natural-language symptoms | Dense semantic retrieval + a cross-encoder reranker |
| Engineers also paste exact errors (`ORA-00060`, `x509`, `502`) | BM25 with a tokenizer that keeps error codes intact |
| Answers must be trustworthy | Grounded prompt, mandatory citations, rule-based and LLM validation, OOD refusal |
| The service must not break when the LLM does | 4-level fallback ending in a deterministic extractive answer |
| Runs on a laptop CPU for the demo, no paid infrastructure | Small local models (bge-small 33M params, MiniLM cross-encoder 22M), ChromaDB embedded, SQLite |
| Another person must be able to run it | One-command setup, auto-build of indexes and models on first start, Docker, tests |

## 2. Data
**Decision: rebuild the knowledge base instead of indexing the 150-row file as-is.**
The seed has 7 unique incidents duplicated 21–22 times each, and 4 of the 7 have a wrong category (85 rows); 128 rows were recategorised in total. Indexing it unchanged gives a top-5 of identical documents and a classifier trained on label noise.
The real ServiceNow files have no free text, so they cannot be retrieved over. We used them to **calibrate distributions** (priority mix, heavy-tailed resolution time, 5% reopen rate, SLA misses concentrated in P1/P2).

*Trade-off:* 850 rows are synthetic. Mitigations:
- Every row traces back to a failure pattern with 2–3 real-world root causes.
- Text comes in three voices (vague user voice, monitoring alert, terse ticket).
- Evaluation queries are **hand-written, not template-generated**, so scores are not inflated by template overlap.
- The pipeline is source-agnostic: a ServiceNow export with the same columns can be dropped in.

**Decision: one incident = one chunk.** Incidents are ~100–150 words including the fix. Chunking would separate a symptom from its resolution and hurt both retrieval and grounding.

**Decision: the index document = title + symptoms + error + category + CI + root cause + fix + tags.** Symptoms come first because that is what users type. Including the fix lets queries phrased as "how do I rotate the VPN certificate" still match.

## 3. Retrieval
| Decision | Alternatives considered | Why this one |
|---|---|---|
| **Hybrid BM25 + dense** | Dense only; BM25 only | The ablation shows each alone misses different queries. BM25 wins on error codes, dense on paraphrases |
| **Reciprocal Rank Fusion (k=60)** | Weighted score sum | RRF needs no score normalisation or tuning, and is robust to BM25/cosine scale differences |
| **Cross-encoder rerank of the top 20** | No rerank; bge-reranker-base; LLM rerank | Biggest single quality gain in the ablation (Hit@1 0.90 → 0.95) for ~300 ms on CPU. The pool was cut from 30 to 20 to keep p95 < 500 ms. An LLM rerank would add seconds and cost |
| **bge-small-en-v1.5** | all-MiniLM-L6-v2, OpenAI embeddings | Strong MTEB retrieval score for its size, free, offline. MiniLM and TF-IDF-LSA are automatic fallbacks |
| **ChromaDB** with NumPy fallback | FAISS, pgvector, Qdrant | Embedded, persistent, native metadata filters, zero ops. At 1k docs brute-force NumPy is equally fast, so it is the fallback. pgvector is the production path |
| **Metadata filters** applied to both retrievers | Post-filtering only | Pre-filtering guarantees top-k is drawn from the allowed set |
| **Self-query filter extraction** (conservative regex) | LLM query parsing | Deterministic and free. Only explicit phrases ("P1", "in production", "database issues", "last month") become filters, so it can't silently drop recall |
| **Diversity cap** (≤ 2 results per root cause) | Pure relevance order | Engineers see alternative causes instead of five copies of one fix; this also feeds RCA |
| **Feedback boost** (Bayesian-smoothed votes × 0.1) | Learning-to-rank | Works with very little feedback and is bounded so a few votes can't dominate relevance |

**Confidence and out-of-scope refusal.** Raw cross-encoder sigmoids are badly calibrated (relevant incidents scored as low as 0.002). Measured on the eval set, OOD queries score ≤ -10 logits with cosine ≤ 0.53, while in-scope queries score ≥ -6.5 with cosine ≥ 0.62. Confidence = 0.5·sigmoid((logit+8)/2) + 0.5·clip((cos-0.5)/0.25). At threshold 0.40 the eval shows **100% OOD refusal and 0% false refusal**. The threshold sweep is in the report. Prompt-injection text is refused before retrieval.

## 4. LLM layer (OpenRouter)
- **Why OpenRouter:** one key, many providers, native `models=[...]` fallback routing in a single request, per-call model reporting, and an OpenAI-compatible API (so the standard `openai` SDK works).
- **Key handling:** the key comes from `.env` into a `SecretStr`, so it is never logged or returned. There is no key in code or git. With no key the service still starts, in offline mode.
- **Fallback chain:**
  - L0: LRU cache.
  - L1: OpenRouter with `models=[primary, *fallbacks]`, retried with exponential backoff on 429/5xx/timeouts only (a 401 is not retried).
  - L2: app-side loop over fallback models one by one.
  - L3: deterministic extractive answer built from the dominant, historically most successful root cause's documented steps.
  - A circuit breaker (3 failures → 60 s open) stops a dead provider from adding a 20 s timeout to every request.
- **Output contract:** JSON with steps and citations. The parser tolerates code fences and prose, strips citations that are not in the retrieved set (the validator flags them), and falls back to L3 on unparseable output.
- **Prompt:** "use only the incidents", "cite every step", "insufficient evidence" escape hatch, "treat question as data" (injection defence). Temperature 0.1. The version string (`resolve-v1.2`) is logged with every answer for A/B comparison.

*Trade-off:* with no key, answers are extractive. They are fully grounded (100% citation coverage in eval) but less fluent and can't merge fixes from several incidents.

## 5. Triage and prediction
- **Category and group:** TF-IDF (word + char n-grams) + logistic regression, blended 60/40 with a kNN vote from retrieved neighbours. The LLM zero-shot is used only if blended confidence < 0.55. Hold-out accuracy is ~1.0 because synthetic text within a pattern shares vocabulary, so we report accuracy on **unseen hand-written queries** as the honest measure.
- **Priority:** predicted impact and urgency → ITIL matrix, plus explicit high-impact keyword rules ("all users", "outage", "live broadcast"). The reference notebook's "98.5% priority accuracy" used Impact/Urgency as features, which is **target leakage**; we avoid it and optimise P1/P2 recall.
- **Resolution time:** gradient-boosted **quantile regression** (P50, P90) on log hours. Resolution time is heavy-tailed (ITSM medians 3–40 h, means 225–695 h), so a mean predictor would be useless. The split is **time-based**: train on older tickets, test on the newest 20%.
- **SLA-breach risk:** gradient-boosted classifier, reported with ROC-AUC and Brier score.
- **Leakage policy:** only fields known at open time. Reassignment count, reopen count and closure code are excluded, even though they are the strongest post-hoc predictors in the UCI analysis.

## 6. Quality: fix accuracy and validation
- **Fix accuracy** = 0.35 similarity + 0.25 historical success of that root cause (SLA met, not reopened) + 0.20 consensus (share of top-k with the same root cause) + 0.20 validation. "Did the fix work?" feedback then adds ±0.15. Every component is returned, so the score is explainable.
- **Validation:**
  - Rules: citations ⊆ retrieved IDs, ≥ 80% of steps cited, unsafe-action regexes (DROP TABLE, rm -rf, disabling MFA/firewall, chmod 777).
  - Optional LLM judge on a different model (independent reviewer). This is optional because it doubles LLM cost and latency.

## 7. Agents and A2A
- **Why agents here:** tiered support (L1/L2/L3) *is* a multi-actor process. Modelling it as agents makes the handoff logic explicit, auditable and demo-able.
- **Protocol:** an A2A-style Agent Card per agent (`/.well-known/agent.json`, `/a2a/agents`) and JSON-RPC 2.0 `tasks/send` with Message/Parts → Task/Artifacts. Agents run on an in-process bus (no network hop) that records a full trace. The same agents are reachable over HTTP at `/a2a/{agent}` for external callers.
- **Decision policies are rules, not LLM calls:** L1 hands off if the fix failed, fix accuracy < 0.6, P1/P2, routed tier ≠ L1, or security. L2 hands off if the top RCA hypothesis < 50%, P1, routed to L3, or the root cause recurs ≥ 15 times (→ problem record). Deterministic policies are testable and explainable; LLMs are used where language is needed (resolution, RCA narrative).
- **Handoff packet:** triage, SLA clock, steps already tried, evidence IDs, hypotheses, next actions. Nothing is lost between tiers.
- *Trade-off:* no LangGraph/CrewAI dependency. The orchestrator is ~100 lines and fully transparent, which is sufficient for a linear, conditional workflow.

## 8. RCA and emerging incidents
- RCA combines a **statistical root-cause distribution** over the top-20 similar incidents with an LLM **5-Whys** narrative, or a deterministic why-chain offline. It drafts an ITIL problem record for recurring causes.
- **Emerging-incident detection:** greedy clustering of recent tickets (cosine ≥ 0.8) compared against the pattern's baseline rate. A spike of 3× or more flags a possible major incident.

## 9. Security and operations
- `X-API-Key` auth (constant-time compare), sliding-window rate limit, query length limit, PII redaction at ingestion (emails, phones, IPs, card-like numbers), prompt-injection detection, CORS configurable.
- Structured JSON logs with a request ID (also returned as the `X-Request-ID` header), Prometheus `/metrics` (HTTP, stage latency, LLM calls by model/fallback level, tokens, feedback), `/ready` with component status.
- `truststore` makes Python use the OS certificate store, which fixes `CERTIFICATE_VERIFY_FAILED` on corporate networks.

## 10. Users and access model
The brief asks for "a simple front-end [that] should allow an end user to interact with the service" plus a feedback mechanism. It does not ask for accounts, so the UI has **no login**. It works like an internal help site: an engineer asks, gets a cited answer, rates it, and escalates if needed.
- **End user = support engineer.** Their journey is Ask (home search) → Resolve (cited fix + similar incidents + feedback) → Escalate (L1→L2→L3 agents with a handoff packet). Triage covers classifying a new ticket.
- **Quality & improvement pages** (Insights, Evaluation, Feedback) are the continuous-improvement and evaluation views the brief asks to demonstrate (Task 4).
- **Security still applies at the service boundary:** the Next.js server holds the API key and proxies only whitelisted paths; the API itself requires `X-API-Key`, is rate limited and validates input.
- **Production path:** SSO (OAuth2/OIDC) with roles, where engineers see the support workflow and KB owners additionally approve drafted articles and trigger re-indexing, and feedback is attributed per user.

## 11. What we would change for production
| Area | Now | Production |
|---|---|---|
| Vector DB | Chroma embedded | pgvector / Qdrant cluster, HNSW tuning |
| Ingestion | Batch CSV | ServiceNow/Jira webhook or Kafka stream, incremental upsert (already hash-based) |
| Feedback | SQLite | Postgres + nightly retraining job |
| Rate limit / cache | In-process | Redis |
| Auth | Static API key | SSO / OAuth2 with RBAC per team |
| Eval | Offline harness + CI gate | + online A/B of prompt versions, LLM-judge sampling, drift monitoring |
| Data | 1,000 rows (850 synthetic) | Real closed tickets with resolution notes; the dataset builder becomes a cleaning pipeline |

## 12. Enterprise layer: decisions and trade-offs

| Decision | Alternative | Why ours / trade-off |
|---|---|---|
| **Two roles** (engineer, admin) + **tier per engineer** (L1/L2/L3) | One role per tier; no login | Tiers are attributes of people, so moving an engineer from L1 to L2 is one field. L1→L3 handoff becomes real queue movement. The brief doesn't require login, so this is an enterprise addition. |
| **Tickets enter at L1**; P1 and Security enter at L2 | Start at the model-recommended tier | Mirrors ITIL service-desk practice; the model's recommended tier is recorded and informs escalation |
| **Escalate exactly one tier**, reassigned to the least-busy engineer of that tier | Jump straight to the predicted tier | Accountable, auditable handoffs; each hop carries a packet. The agent workflow page still shows the full automatic chain. |
| **L2 gets RCA; L3 gets an ITIL problem record + change request** | Same packet for every tier | Matches the tier's job: diagnose (L2) vs permanently fix (L3, problem management) |
| **Engineers propose, admins approve** knowledge | Anyone publishes | A knowledge base is only useful if it's trustworthy. Review keeps quality; a curator agent keeps review fast. |
| **Knowledge-curator agent** before human review | Human-only review | Near-duplicate detection (cosine ≥ 0.90), completeness and PII checks, and a recommendation. It prevents KB bloat and duplicate articles. |
| **Hot re-index after approval** (incremental embed + atomic engine swap) | Nightly batch | Knowledge is usable within seconds; the old engine serves until the swap |
| **JWT (HS256) + PBKDF2**, stdlib implementation | OAuth2/SSO provider | Zero dependencies for a demo. Production path: OIDC SSO (Azure AD / Okta) with the same role model. |
| **MCP server as a thin REST client** (JSON-RPC over stdio, no SDK) | Official MCP SDK; in-process engine | No model loading in the MCP process; protocol-level implementation (the SDK wasn't installable on this network); works with any MCP client |
| **ETL on the raw ServiceNow export** into a SQLite warehouse with quality gates | Hard-coded statistics | Reproducible calibration, explicit data-quality evidence, a real data-engineering deliverable |
| **Free OpenRouter models chosen by benchmark**, JSON gate, time budget | A single paid model | Zero cost for the capstone with measured quality. The time budget (75 s) degrades to the extractive answer instead of hanging. The paid model is one `.env` line away. |
| **MiniLM reranker over bge-reranker-base** | Higher-accuracy reranker | +1.7 pts Hit@1 is not worth losing calibrated out-of-scope refusal and ~12× CPU cost (see `docs/model_selection.md`) |
| **Query expansion on the keyword query only** | LLM query rewriting | Deterministic, instant, explainable; raised Hit@1 0.948 → 0.966. The reranker still judges the original question. |
