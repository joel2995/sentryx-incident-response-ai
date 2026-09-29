# Evaluation (Task 4): how the system is evaluated

One command evaluates every layer and writes `reports/eval_report.md` + `reports/eval_results.json`. The admin **Evaluation** page renders the JSON.
```bash
python -m app.evaluation.run_eval --gate     # --judge adds the LLM-as-judge (needs a working key); --gate fails on any regression
```
CI runs the same command with `--gate` (LLM offline, so no quota is used). The build fails if any quality gate drops.

## Evaluation set
`data/processed/eval_queries.csv`: 64 queries **written by hand, not generated from the KB templates**.
- 50 paraphrases in vague user language, including the 4 sample questions from the brief;
- 8 keyword/error-code queries (`ORA-00060 deadlock`, `x509 certificate has expired`, …);
- 6 out-of-scope queries, including a prompt injection, which must be refused.

The relevance label is the expected failure pattern (~20 relevant incidents each). The Copilot's intent classifier has its own held-out set of 30 phrasings (`app/assistant/intents.py → TEST`).

## What is measured
| # | Layer | Metrics | Why |
|---|---|---|---|
| 1 | Retrieval ablation | Hit@1/3/5, MRR@10, nDCG@10, P@5, Category@1, p50/p95 latency for 5 configurations | Proves each component (BM25, dense, fusion, rerank, expansion) earns its place |
| 2 | Safety | Out-of-scope refusal, false refusal, threshold sweep | Refusing beats a hallucinated fix; the sweep justifies the 0.40 threshold |
| 3 | Triage | Accuracy on unseen queries (+ training hold-out, P1/P2 recall) | Hold-out alone is optimistic on synthetic text |
| 4 | Resolution | Grounded rate, citation coverage, invalid citations, safety flags, root-cause top-1, token-F1 vs documented steps, fix accuracy, optional LLM-judge pass rate, latency | Faithfulness first, then usefulness |
| 5 | ML fallback | Correct-pattern rate of the served fix: ML selector vs the hand-written rule (plus training CV) | Proves the level-3 fallback is worth its model |
| 6 | Copilot NLU | Intent accuracy on held-out phrasings, per intent, with errors listed | The chatbot routes correctly |
| 7 | Scorecard | 10 quality gates with targets (below) | One pass/fail view; CI enforcement |

## Results (latest run, CPU laptop, LLM offline, so level 3 answers)
| Config | Hit@1 | Hit@5 | MRR@10 | nDCG@10 | p95 ms |
|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.948 | 0.914 | 0.862 | 4 |
| Dense only | 0.845 | 0.931 | 0.880 | 0.814 | 30 |
| Hybrid (RRF) | 0.897 | 0.931 | 0.914 | 0.869 | 32 |
| Hybrid + rerank | 0.948 | 0.983 | 0.960 | 0.920 | 426 |
| **+ query expansion (production)** | **0.966** | **1.000** | **0.980** | **0.944** | 422 |

| Gate | Value | Target |
|---|---|---|
| Retrieval Hit@1 / Hit@5 | 0.966 / 1.000 | ≥ 0.90 / ≥ 0.95 |
| Retrieval p95 latency | 422 ms | ≤ 1500 ms |
| Out-of-scope refusal / false refusal | 1.00 / 0.00 | ≥ 0.95 / ≤ 0.05 |
| Triage category accuracy (unseen) | 0.914 | ≥ 0.80 |
| Grounded answers / citation coverage | 1.00 / 1.00 | ≥ 0.95 / ≥ 0.90 |
| ML fallback correct pattern | 0.983 (rule: 0.897) | ≥ 0.90 |
| Copilot intent accuracy | 0.967 | ≥ 0.90 |

Other results from the same run:
- Root-cause top-1 is 96.6%.
- Models (`docs/model_card.md`):
  - resolution time: MAE 22.4 h vs a 25.1 h baseline, P90 coverage 0.86;
  - SLA-breach risk: ROC-AUC 0.70;
  - answer selector: CV selection accuracy 0.727 vs 0.582 for the rule.
- With a working OpenRouter key, section 4 measures the LLM answers instead (`llm_meta.fallback_level` 1-2). Add `--judge` for the independent LLM-as-judge verdict.

**LangSmith mirror:** `python -m app.evaluation.langsmith_eval` runs the same 64 queries as a LangSmith experiment (Hit@1, Hit@5, correct refusal), so variants can be compared side by side.
