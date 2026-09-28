# Evaluation (Task 4)

The full, regenerated report is `reports/eval_report.md` (plus `reports/eval_results.json`, which the UI renders). Run it with:
```bash
python -m app.evaluation.run_eval            # add --judge to use the LLM validator as judge (needs an API key)
```

## Evaluation set
`data/processed/eval_queries.csv` has 64 queries, **written by hand and not generated from the KB templates**:
- 50 paraphrases, one per failure pattern in vague user language. These include the 4 sample questions from the brief (`query_type=brief_sample`).
- 8 keyword/error-code queries (`ORA-00060 deadlock`, `x509 certificate has expired`, …).
- 6 out-of-scope queries, including a prompt-injection attempt, which must be refused.

Relevance label = the expected failure pattern (`pattern_id`); each pattern has ~20 relevant incidents.

## Metrics and why
| Layer | Metric | Why |
|---|---|---|
| Retrieval | Hit@1/3/5, MRR@10, nDCG@10, P@5, Category@1 | Hit@k and MRR answer "is the right fix near the top?"; nDCG/P@5 reward several relevant incidents (useful for RCA consensus) |
| Safety | OOD refusal rate, false-refusal rate, threshold sweep | Refusing is better than a hallucinated fix; the sweep justifies the threshold |
| Triage | Accuracy on unseen queries; hold-out accuracy/macro-F1; P1/P2 recall | Hold-out alone is optimistic on synthetic text |
| Prediction | MAE of P50 vs global-median baseline, P90 coverage, SLA ROC-AUC / Brier | Heavy-tailed target → quantiles; time-based split |
| Resolution | Grounded rate, citation coverage, invalid-citation rate, safety-flag rate, step token-F1 vs ground-truth steps, root-cause top-1 accuracy, mean fix accuracy, optional LLM-judge pass rate | Faithfulness first, then usefulness |
| System | p50/p95 latency per configuration | Keeps the reranker within the < 500 ms budget |

## Results (latest run, CPU laptop, LLM offline → extractive answers)
| Config | Hit@1 | Hit@5 | MRR@10 | nDCG@10 | p95 ms |
|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.948 | 0.917 | 0.866 | 4 |
| Dense only | 0.845 | 0.931 | 0.880 | 0.816 | 27 |
| Hybrid (RRF) | 0.897 | 0.931 | 0.914 | 0.873 | 29 |
| **Hybrid + rerank** | **0.948** | **0.983** | **0.959** | **0.920** | 433 |

- All 4 sample questions from the brief and all 8 keyword queries: Hit@1 = 1.0.
- Out of scope: **100% refused, 0% false refusals** at threshold 0.40 (min in-scope confidence 0.59 vs max OOD 0.15).
- Triage on unseen queries: category 91.4%, assignment group 86.2%.
- Resolution (extractive mode): grounded 100%, citation coverage 100%, root-cause top-1 94.8%, step token-F1 0.675.
- Resolution-time model: MAE 22.3 h vs 25.1 h for the global-median baseline, P90 coverage 0.855. SLA-breach AUC 0.71.

**Remaining misses** (Hybrid + rerank, top-1), with the rank of the correct pattern:
- "servers maxed out on CPU … crawling" → thread-pool exhaustion (correct PERF-01 at rank 9).
- "overnight batch still running in the morning" → peak-hour slowness (correct at rank 3).
- "after maintenance the app can't talk to the database" → DB connection limit (firewall change at rank 5).

These are genuinely confusable symptom pairs. The diversity cap and the root-cause shares surface the alternatives to the engineer. Next improvement: query expansion for colloquialisms ("maxed out" → "100% / saturated"), and more paraphrase variety in the CPU pattern.

**CI gate:** `tests/test_system.py::test_eval_gate_hit_at_5` fails the build if Hit@5 of the production config drops below 0.93.
