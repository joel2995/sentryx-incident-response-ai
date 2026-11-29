# Evaluation Report

Generated 2026-09-30T12:19:38 · embeddings `BAAI/bge-small-en-v1.5` · reranker `cross-encoder/ms-marco-MiniLM-L-6-v2` · LLM mode `offline`

Queries: 58 in-scope (hand-written paraphrases + keyword queries, **not** generated from KB templates) and 6 out-of-scope / prompt-injection queries.

## 1. Retrieval ablation (relevance = same failure pattern)

| Config | Hit@1 | Hit@3 | Hit@5 | MRR@10 | nDCG@10 | P@5 | Category@1 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.931 | 0.948 | 0.914 | 0.862 | 0.886 | 0.897 | 5.5 | 12.6 |
| Dense only | 0.845 | 0.914 | 0.931 | 0.880 | 0.814 | 0.821 | 0.879 | 36.7 | 216.1 |
| Hybrid (RRF) | 0.897 | 0.914 | 0.931 | 0.914 | 0.869 | 0.886 | 0.914 | 31.9 | 36.7 |
| Hybrid + rerank | 0.948 | 0.966 | 0.983 | 0.960 | 0.920 | 0.941 | 0.966 | 423.2 | 497.6 |
| Hybrid + rerank + expansion | 0.966 | 1.000 | 1.000 | 0.980 | 0.944 | 0.972 | 0.983 | 441.3 | 521.6 |

**By query type (Hybrid + rerank + expansion):** brief_sample: Hit@1 1.0, MRR 1.0, keyword: Hit@1 1.0, MRR 1.0, paraphrase: Hit@1 0.957, MRR 0.975

**Top-1 misses (Hybrid + rerank):**

| Query | Expected | Got | MRR |
|---|---|---|---|
| One of our servers is maxed out on CPU all the time and everything on it is crawling. What | PERF-01 | PERF-02 | 0.333 |
| After last night's maintenance our app can't talk to the database anymore, it just times o | NET-04 | DB-01 | 0.5 |

## 2. Out-of-scope refusal

Threshold in use **0.4** → OOD refusal rate **1.0**, false refusal rate on in-scope **0.0** (min in-scope confidence 0.589, max OOD confidence 0.153).

| Threshold | OOD refused | In-scope wrongly refused |
|---|---|---|
| 0.05 | 0.167 | 0.0 |
| 0.1 | 0.5 | 0.0 |
| 0.2 | 1.0 | 0.0 |
| 0.3 | 1.0 | 0.0 |
| 0.35 | 1.0 | 0.0 |
| 0.4 | 1.0 | 0.0 |
| 0.5 | 1.0 | 0.0 |
| 0.6 | 1.0 | 0.017 |
| 0.7 | 1.0 | 0.017 |

## 3. Triage

On the unseen hand-written queries: category accuracy **0.914**, assignment-group accuracy **0.879** (n=58).

Hold-out metrics from training (`storage/models/metrics.json`):

```json
{
  "category": {
    "accuracy": 1.0,
    "macro_f1": 1.0,
    "n_test": 201
  },
  "assignment_group": {
    "accuracy": 0.995,
    "macro_f1": 0.997,
    "n_test": 201
  },
  "impact": {
    "accuracy": 0.428,
    "macro_f1": 0.389,
    "n_test": 201
  },
  "urgency": {
    "accuracy": 0.483,
    "macro_f1": 0.446,
    "n_test": 201
  },
  "priority": {
    "accuracy": 0.478,
    "macro_f1": 0.34,
    "p1_p2_recall": 0.649,
    "note": "impact/urgency are only partly inferable from text; P1/P2 recall matters most"
  },
  "resolution_time": {
    "mae_p50_hrs": 22.36,
    "mae_baseline_global_median_hrs": 25.09,
    "p90_coverage": 0.856,
    "n_test": 201,
    "split": "time-based (last 20% by opened_at)"
  },
  "sla_breach": {
    "roc_auc": 0.702,
    "brier": 0.199,
    "base_rate": 0.304
  }
}
```

> Category/group hold-out scores are near 1.0 because synthetic descriptions of one pattern share vocabulary; the unseen-query numbers above are the honest measure. Impact/urgency are only partly inferable from text, so priority uses the ITIL matrix plus explicit high-impact keyword rules, and P1/P2 recall is the metric we optimise.

## 4. Resolution quality

Answer mode: {'extractive': 58}

| Metric | Value |
|---|---|
| grounded rate | 1.0 |
| citation coverage | 1.0 |
| invalid citation rate | 0.0 |
| safety flag rate | 0.0 |
| step token f1 vs ground truth | 0.697 |
| root cause top1 accuracy | 0.966 |
| mean fix accuracy | 0.761 |
| llm judge pass rate | None |
| latency p50 ms | 457.6 |
| latency p95 ms | 532.2 |

*grounded* = every step cites a retrieved incident (rules) and, with `--judge`, the LLM validator passes it.

## 5. ML fallback (level 3 - no LLM available)

Selector in use: **ml**. On the unseen hand-written queries the served fix belongs to the correct failure pattern **0.983** of the time with the ML selector vs **0.897** with the hand-written rule.
Training (exact root cause, grouped 5-fold CV): {'logistic_regression': 0.6758, 'gradient_boosting': 0.7272} vs rule 0.582.

## 6. Rex - the troubleshooting chat

**Understanding:** intent accuracy **0.92** on 25 held-out phrasings (12 intents, 132 training phrasings).

**Simulated conversations** (58 eval queries; the simulated engineer answers fact questions with *not sure* and reports a step as working only on the true failure pattern): resolved **1.0**, first cause right **0.983**, 1.07 steps to resolution on average, 0.45 clarifying questions per conversation; outcomes {'resolved': 58}.

| Text | Expected | Predicted |
|---|---|---|
| the nightly batch did not finish | problem | failed |
| great, that did the trick | worked | failed |

## 7. Scorecard - 11/11 quality gates passed

| Gate | Value | Target | Result |
|---|---|---|---|
| Retrieval Hit@1 | 0.966 | >= 0.9 | PASS |
| Retrieval Hit@5 | 1.0 | >= 0.95 | PASS |
| Retrieval p95 latency (ms) | 521.6 | <= 1500 | PASS |
| Out-of-scope refusal rate | 1.0 | >= 0.95 | PASS |
| False refusal rate | 0.0 | <= 0.05 | PASS |
| Triage category accuracy (unseen) | 0.914 | >= 0.8 | PASS |
| Grounded answers | 1.0 | >= 0.95 | PASS |
| Citation coverage | 1.0 | >= 0.9 | PASS |
| ML fallback correct pattern | 0.983 | >= 0.9 | PASS |
| Rex intent accuracy | 0.92 | >= 0.85 | PASS |
| Rex conversations resolved | 1.0 | >= 0.9 | PASS |
