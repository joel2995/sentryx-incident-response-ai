# Evaluation Report

Generated 2026-09-28T22:41:02 · embeddings `BAAI/bge-small-en-v1.5` · reranker `cross-encoder/ms-marco-MiniLM-L-6-v2` · LLM mode `offline`

Queries: 58 in-scope (hand-written paraphrases + keyword queries, **not** generated from KB templates) and 6 out-of-scope / prompt-injection queries.

## 1. Retrieval ablation (relevance = same failure pattern)

| Config | Hit@1 | Hit@3 | Hit@5 | MRR@10 | nDCG@10 | P@5 | Category@1 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| BM25 only | 0.897 | 0.931 | 0.948 | 0.917 | 0.866 | 0.893 | 0.897 | 3.0 | 5.1 |
| Dense only | 0.845 | 0.914 | 0.931 | 0.880 | 0.816 | 0.824 | 0.879 | 30.4 | 35.2 |
| Hybrid (RRF) | 0.897 | 0.914 | 0.931 | 0.914 | 0.873 | 0.890 | 0.914 | 30.6 | 36.9 |
| Hybrid + rerank | 0.948 | 0.966 | 0.983 | 0.959 | 0.920 | 0.941 | 0.966 | 426.0 | 508.0 |
| Hybrid + rerank + expansion | 0.966 | 1.000 | 1.000 | 0.980 | 0.944 | 0.972 | 0.983 | 419.4 | 484.2 |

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
    "n_test": 200
  },
  "assignment_group": {
    "accuracy": 1.0,
    "macro_f1": 1.0,
    "n_test": 200
  },
  "impact": {
    "accuracy": 0.415,
    "macro_f1": 0.379,
    "n_test": 200
  },
  "urgency": {
    "accuracy": 0.48,
    "macro_f1": 0.438,
    "n_test": 200
  },
  "priority": {
    "accuracy": 0.47,
    "macro_f1": 0.353,
    "p1_p2_recall": 0.583,
    "note": "impact/urgency are only partly inferable from text; P1/P2 recall matters most"
  },
  "resolution_time": {
    "mae_p50_hrs": 22.26,
    "mae_baseline_global_median_hrs": 25.14,
    "p90_coverage": 0.855,
    "n_test": 200,
    "split": "time-based (last 20% by opened_at)"
  },
  "sla_breach": {
    "roc_auc": 0.713,
    "brier": 0.197,
    "base_rate": 0.305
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
| step token f1 vs ground truth | 0.694 |
| root cause top1 accuracy | 0.966 |
| mean fix accuracy | 0.751 |
| llm judge pass rate | None |
| latency p50 ms | 429.5 |
| latency p95 ms | 482.5 |

*grounded* = every step cites a retrieved incident (rules) and, with `--judge`, the LLM validator passes it.
