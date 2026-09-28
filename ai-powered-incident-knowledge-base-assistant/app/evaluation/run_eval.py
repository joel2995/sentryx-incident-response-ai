"""Evaluation harness: retrieval ablation, OOD refusal, triage on unseen queries, generation quality, latency.

Usage:  python -m app.evaluation.run_eval [--no-generation] [--judge] [--limit N]
Writes: reports/eval_report.md, reports/eval_results.json
"""
import argparse
import json
import math
import statistics
import time
from datetime import datetime

import numpy as np
import pandas as pd

from app.core.config import ROOT_DIR, get_settings
from app.core.logging import setup_logging
from app.engine import Engine
from app.retrieval.tokenizer import tokenize
from app.schemas.models import SearchFilters, SearchOptions, TriageRequest

CONFIGS = {
    "BM25 only": SearchOptions(use_bm25=True, use_dense=False, use_rerank=False, use_feedback=False, diversify=False, auto_filters=False, expand=False),
    "Dense only": SearchOptions(use_bm25=False, use_dense=True, use_rerank=False, use_feedback=False, diversify=False, auto_filters=False, expand=False),
    "Hybrid (RRF)": SearchOptions(use_bm25=True, use_dense=True, use_rerank=False, use_feedback=False, diversify=False, auto_filters=False, expand=False),
    "Hybrid + rerank": SearchOptions(use_bm25=True, use_dense=True, use_rerank=True, use_feedback=False, diversify=False, auto_filters=False, expand=False),
    "Hybrid + rerank + expansion": SearchOptions(use_bm25=True, use_dense=True, use_rerank=True, use_feedback=False, diversify=False, auto_filters=False, expand=True),
}


def retrieval_metrics(ranked_patterns: list[str], expected: str, n_relevant: int) -> dict:
    rel = [1 if p == expected else 0 for p in ranked_patterns[:10]]
    first = next((i for i, r in enumerate(rel) if r), None)
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rel))
    idcg = sum(1 / math.log2(i + 2) for i in range(min(10, n_relevant)))
    return {"hit@1": float(first == 0), "hit@3": float(first is not None and first < 3),
            "hit@5": float(first is not None and first < 5), "mrr@10": 0.0 if first is None else 1 / (first + 1),
            "ndcg@10": dcg / idcg if idcg else 0.0, "precision@5": sum(rel[:5]) / 5}


def token_f1(a: str, b: str) -> float:
    ta, tb = set(tokenize(a)), set(tokenize(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    if not inter:
        return 0.0
    p, r = inter / len(ta), inter / len(tb)
    return 2 * p * r / (p + r)


def pct(vals, q):
    return round(float(np.percentile(vals, q)), 1) if vals else 0.0


def run(no_generation: bool = False, judge: bool = False, limit: int | None = None) -> dict:
    s = get_settings()
    setup_logging("WARNING")
    eng = Engine(s)
    ev = pd.read_csv(s.eval_path)
    if limit:
        ev = pd.concat([ev[ev.query_type != "out_of_scope"].head(limit), ev[ev.query_type == "out_of_scope"]])
    ins = ev[ev.expected_pattern_id != "NONE"]
    ood = ev[ev.expected_pattern_id == "NONE"]
    pat_counts = eng.df.pattern_id.value_counts().to_dict()
    df = eng.df
    results: dict = {"generated_at": datetime.now().isoformat(timespec="seconds"), "n_in_scope": len(ins), "n_out_of_scope": len(ood),
                     "embedding_model": eng.embedder.name, "reranker": eng.reranker.name if eng.reranker.available else None,
                     "llm_mode": eng.llm.status()["mode"]}

    # warm-up (model lazy init) so latency numbers are steady-state
    eng.retriever.search("warm up query database timeout", top_k=5)

    # ---------------- 1. retrieval ablation
    ablation, per_query = {}, []
    for name, opt in CONFIGS.items():
        rows, lats = [], []
        for q in ins.itertuples():
            t = time.perf_counter()
            rr = eng.retriever.search(q.query, SearchFilters(), top_k=10, options=opt)
            lats.append((time.perf_counter() - t) * 1000)
            pats = [df.at[h.row, "pattern_id"] for h in rr.hits]
            m = retrieval_metrics(pats, q.expected_pattern_id, pat_counts.get(q.expected_pattern_id, 20))
            m["category@1"] = float(bool(rr.hits) and df.at[rr.hits[0].row, "category"] == q.expected_category)
            rows.append(m)
            if name == "Hybrid + rerank + expansion":
                per_query.append({"query_id": q.query_id, "type": q.query_type, "expected": q.expected_pattern_id,
                                  "top1": pats[0] if pats else None, "hit@1": m["hit@1"], "mrr": round(m["mrr@10"], 3),
                                  "confidence": rr.confidence, "query": q.query[:90]})
        agg = {k: round(statistics.mean(r[k] for r in rows), 3) for k in rows[0]}
        agg["latency_p50_ms"], agg["latency_p95_ms"] = pct(lats, 50), pct(lats, 95)
        ablation[name] = agg
    results["retrieval_ablation"] = ablation
    results["per_query"] = per_query
    by_type = pd.DataFrame(per_query).groupby("type")[["hit@1", "mrr"]].mean().round(3).to_dict("index")
    results["retrieval_by_query_type"] = by_type

    # ---------------- 2. OOD / refusal (production config) + threshold sweep
    conf_in = [eng.retriever.search(q, top_k=5).confidence for q in ins["query"]]
    conf_out = [eng.retriever.search(q, top_k=5).confidence for q in ood["query"]]
    sweep = []
    for th in [0.05, 0.1, 0.2, 0.3, 0.35, 0.4, 0.5, 0.6, 0.7]:
        refuse_ood = np.mean([c < th for c in conf_out]) if conf_out else 0
        false_refuse = np.mean([c < th for c in conf_in])
        sweep.append({"threshold": th, "ood_refusal_rate": round(float(refuse_ood), 3), "false_refusal_rate": round(float(false_refuse), 3)})
    results["ood"] = {"threshold_in_use": s.ood_threshold,
                      "ood_refusal_rate": round(float(np.mean([c < s.ood_threshold for c in conf_out])), 3) if conf_out else None,
                      "false_refusal_rate": round(float(np.mean([c < s.ood_threshold for c in conf_in])), 3),
                      "confidence_in_scope_min": round(min(conf_in), 3), "confidence_ood_max": round(max(conf_out), 3) if conf_out else None,
                      "sweep": sweep}

    # ---------------- 3. triage on hand-written (unseen) queries
    tri_rows = []
    for q in ins.itertuples():
        t = eng.triage_svc.triage(TriageRequest(text=q.query))
        exp_group = df[df.pattern_id == q.expected_pattern_id].assignment_group.mode().iat[0]
        tri_rows.append({"cat": t.category == q.expected_category, "group": t.assignment_group == exp_group})
    results["triage_unseen_queries"] = {"category_accuracy": round(np.mean([r["cat"] for r in tri_rows]), 3),
                                        "assignment_group_accuracy": round(np.mean([r["group"] for r in tri_rows]), 3),
                                        "n": len(tri_rows)}
    results["model_holdout_metrics"] = eng.models.metrics

    # ---------------- 4. generation quality (LLM if configured, else extractive)
    if not no_generation:
        gen, lats = [], []
        for q in ins.itertuples():
            t = time.perf_counter()
            r = eng.resolve(q.query, include_triage=False, validate_with_llm=judge, log_endpoint=None)
            lats.append((time.perf_counter() - t) * 1000)
            gt_steps = set(" ".join(x) for x in df[df.pattern_id == q.expected_pattern_id].steps_list)
            gt = " ".join(gt_steps)
            gen_txt = " ".join(st.action for st in (r.resolution.steps if r.resolution else []))
            rc_ok = bool(r.resolution and r.resolution.likely_root_causes) and \
                r.resolution.likely_root_causes[0].root_cause in set(df[df.pattern_id == q.expected_pattern_id].root_cause)
            gen.append({"grounded": r.validation.grounded if r.validation else False,
                        "citation_coverage": r.validation.citation_coverage if r.validation else 0.0,
                        "invalid_citations": len(r.validation.invalid_citations) if r.validation else 0,
                        "safety_flags": len(r.validation.safety_flags) if r.validation else 0,
                        "step_token_f1": token_f1(gen_txt, gt), "root_cause_top1": rc_ok,
                        "fix_accuracy": r.fix_accuracy.score if r.fix_accuracy else 0.0,
                        "mode": r.llm_meta.mode, "fallback_level": r.llm_meta.fallback_level,
                        "llm_verdict_pass": (r.validation.llm_verdict == "pass") if r.validation and r.validation.llm_verdict else None})
        g = pd.DataFrame(gen)
        results["generation"] = {
            "mode_counts": g["mode"].value_counts().to_dict(),
            "grounded_rate": round(g["grounded"].mean(), 3), "citation_coverage": round(g["citation_coverage"].mean(), 3),
            "invalid_citation_rate": round((g["invalid_citations"] > 0).mean(), 3),
            "safety_flag_rate": round((g["safety_flags"] > 0).mean(), 3),
            "step_token_f1_vs_ground_truth": round(g["step_token_f1"].mean(), 3),
            "root_cause_top1_accuracy": round(g["root_cause_top1"].mean(), 3),
            "mean_fix_accuracy": round(g["fix_accuracy"].mean(), 3),
            "llm_judge_pass_rate": round(g["llm_verdict_pass"].dropna().mean(), 3) if g["llm_verdict_pass"].notna().any() else None,
            "latency_p50_ms": pct(lats, 50), "latency_p95_ms": pct(lats, 95)}

    out_dir = ROOT_DIR / "reports"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "eval_results.json").write_text(json.dumps(results, indent=2, default=str))
    (out_dir / "eval_report.md").write_text(render_md(results), encoding="utf-8")
    return results


def render_md(r: dict) -> str:
    L = [f"# Evaluation Report\n\nGenerated {r['generated_at']} · embeddings `{r['embedding_model']}` · reranker `{r['reranker']}` · LLM mode `{r['llm_mode']}`",
         f"\nQueries: {r['n_in_scope']} in-scope (hand-written paraphrases + keyword queries, **not** generated from KB templates) "
         f"and {r['n_out_of_scope']} out-of-scope / prompt-injection queries.\n",
         "## 1. Retrieval ablation (relevance = same failure pattern)\n",
         "| Config | Hit@1 | Hit@3 | Hit@5 | MRR@10 | nDCG@10 | P@5 | Category@1 | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, m in r["retrieval_ablation"].items():
        L.append(f"| {k} | {m['hit@1']:.3f} | {m['hit@3']:.3f} | {m['hit@5']:.3f} | {m['mrr@10']:.3f} | {m['ndcg@10']:.3f} | "
                 f"{m['precision@5']:.3f} | {m['category@1']:.3f} | {m['latency_p50_ms']} | {m['latency_p95_ms']} |")
    L.append("\n**By query type (Hybrid + rerank + expansion):** " + ", ".join(f"{k}: Hit@1 {v['hit@1']}, MRR {v['mrr']}" for k, v in r["retrieval_by_query_type"].items()))
    misses = [q for q in r["per_query"] if q["hit@1"] < 1]
    if misses:
        L += ["\n**Top-1 misses (Hybrid + rerank):**\n", "| Query | Expected | Got | MRR |", "|---|---|---|---|"]
        L += [f"| {q['query']} | {q['expected']} | {q['top1']} | {q['mrr']} |" for q in misses]
    o = r["ood"]
    L += ["\n## 2. Out-of-scope refusal\n",
          f"Threshold in use **{o['threshold_in_use']}** → OOD refusal rate **{o['ood_refusal_rate']}**, false refusal rate on in-scope **{o['false_refusal_rate']}** "
          f"(min in-scope confidence {o['confidence_in_scope_min']}, max OOD confidence {o['confidence_ood_max']}).\n",
          "| Threshold | OOD refused | In-scope wrongly refused |", "|---|---|---|"]
    L += [f"| {x['threshold']} | {x['ood_refusal_rate']} | {x['false_refusal_rate']} |" for x in o["sweep"]]
    t = r["triage_unseen_queries"]
    L += ["\n## 3. Triage\n", f"On the unseen hand-written queries: category accuracy **{t['category_accuracy']}**, "
          f"assignment-group accuracy **{t['assignment_group_accuracy']}** (n={t['n']}).\n", "Hold-out metrics from training (`storage/models/metrics.json`):\n",
          "```json", json.dumps(r["model_holdout_metrics"], indent=2), "```",
          "\n> Category/group hold-out scores are near 1.0 because synthetic descriptions of one pattern share vocabulary; the unseen-query "
          "numbers above are the honest measure. Impact/urgency are only partly inferable from text, so priority uses the ITIL matrix plus "
          "explicit high-impact keyword rules, and P1/P2 recall is the metric we optimise."]
    if "generation" in r:
        g = r["generation"]
        L += ["\n## 4. Resolution quality\n", f"Answer mode: {g['mode_counts']}\n", "| Metric | Value |", "|---|---|"]
        L += [f"| {k.replace('_', ' ')} | {v} |" for k, v in g.items() if k != "mode_counts"]
        L.append("\n*grounded* = every step cites a retrieved incident (rules) and, with `--judge`, the LLM validator passes it.")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-generation", action="store_true")
    ap.add_argument("--judge", action="store_true", help="use the LLM validator as judge (needs API key)")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    res = run(a.no_generation, a.judge, a.limit)
    print(json.dumps({k: res[k] for k in ("retrieval_ablation", "ood", "triage_unseen_queries")}, indent=2))
    if "generation" in res:
        print(json.dumps(res["generation"], indent=2))
