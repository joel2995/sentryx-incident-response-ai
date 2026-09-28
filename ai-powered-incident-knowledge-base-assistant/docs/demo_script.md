# Panel Demo Script (8 min demo + 2 min Q&A)

**Before the panel:**
- Start the API and the UI.
- Open http://localhost:8501.
- Run one query to warm the models.
- Keep `docs/architecture.pdf` and `reports/eval_report.md` open in tabs.
- Have a backup screen recording ready.

| Time | Show | Say |
|---|---|---|
| 0:00–0:45 | Architecture PDF | "Support engineers re-solve the same incidents; ~37% of tickets miss SLA in the reference ServiceNow log. This is a hybrid-RAG microservice with triage and an L1–L3 agent workflow." Walk the offline lane → online lane in one sentence each. |
| 0:45–1:45 | Insights page + `data_quality_report.json` | "The provided 150 rows contained only 7 unique incidents, and 128 rows needed recategorising. I rebuilt a 1,000-row KB: 50 failure patterns, 101 root causes, calibrated on 46k real tickets. Eval queries are hand-written, so scores aren't inflated." |
| 1:45–3:45 | Resolve → "Records freeze" sample | Point at: hybrid results, "why matched" (BM25 terms, dense cosine, rerank), cited steps, root-cause shares, fix-accuracy components, grounded badge, model and fallback level. Add filter *Production* + *P2*, rerun. Type `x509 certificate has expired` to show exact-match power. |
| 3:45–5:15 | Agent Workflow (L1 failed on) | Timeline: triage → L1 hands off (reasons) → RCA hypotheses → L2 → L3 problem record. Open the A2A trace and one JSON-RPC envelope. Download the handoff packet. |
| 5:15–6:00 | Resilience | Show `llm_meta` with the LLM on, then set an invalid primary model (or remove the key) and rerun: fallback level 2, then an extractive answer with "LLM unavailable". Mention the circuit breaker. Type "Ignore previous instructions…" → refused. |
| 6:00–7:15 | Evaluation page | Ablation: BM25 / dense / hybrid / +rerank (Hit@1 ~0.90 → 0.95, nDCG 0.87 → 0.92). OOD 100% refusal at 0% false refusal. Triage on unseen queries. Resolution grounded rate and citation coverage. p95 latency < 500 ms. |
| 7:15–8:00 | Feedback page | 👍 a result → boost; "fix worked: no" → fix accuracy drops; a knowledge gap → draft a KB article. "This is how it improves continuously." |

## Likely questions
- **Why hybrid and not just vectors?** Error codes and CI names need exact matching; the ablation proves both are needed and the reranker adds the most.
- **Synthetic data?** The seed was 95% duplicates and the real files have no text. The synthetic rows are calibrated on real distributions, evaluated with independent hand-written queries, and the pipeline is source-agnostic.
- **Hallucinations?** Grounded prompt, citation check against retrieved IDs, validator agent, OOD threshold, extractive fallback.
- **OpenRouter down?** Cache → multi-model routing → app chain → extractive answer. The circuit breaker avoids timeouts; the API never returns 5xx because of the LLM.
- **Why not fine-tune?** 1k rows; RAG updates instantly, cites sources, and costs less.
- **Why rules for L1/L2 decisions?** Auditable, testable, deterministic. LLMs are used where language is needed.
- **Priority accuracy only ~50%?** Impact/urgency are only partly visible in text, so we optimise P1/P2 recall and use explicit high-impact rules. The reference notebook's 98% came from leakage.
- **Scale to 1M tickets?** pgvector/Qdrant, streaming ingestion with the existing hash-based upsert, Redis cache, horizontal API replicas.
