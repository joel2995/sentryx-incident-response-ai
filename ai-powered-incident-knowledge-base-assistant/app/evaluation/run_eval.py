"""Evaluation harness - how the system is evaluated end to end.

  1. Retrieval ablation     Hit@k, MRR, nDCG, P@5, latency for BM25 / dense / hybrid / +rerank / +expansion
  2. Out-of-scope refusal   refusal and false-refusal rates + threshold sweep
  3. Triage                 category / team accuracy on unseen hand-written queries (+ training hold-out metrics)
  4. Resolution quality     grounded rate, citation coverage, root-cause accuracy, token-F1 vs documented steps, latency
                            (LLM answers when a key works; `--judge` adds the LLM-as-judge verdict)
  5. ML fallback            answer selector (ML) vs the hand-written rule on the unseen queries
  6. Rex (chat)             intent accuracy on held-out phrasings + simulated troubleshooting conversations
  7. Scorecard              quality gates with targets; `--gate` exits non-zero if any gate fails (used in CI)

Usage:  python -m app.evaluation.run_eval [--no-generation] [--judge] [--limit N] [--gate]
Writes: reports/eval_report.md, reports/eval_results.json (shown on Admin -> Evaluation)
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

    # ---------------- 5. ML fallback: learned answer selector vs the hand-written rule (unseen queries)
    from app.services.answer_selector import AnswerSelector
    rule = AnswerSelector()
    fb = {"ml": [], "heuristic": []}
    rc_pattern = df.drop_duplicates("root_cause_id").set_index("root_cause_id")["pattern_id"].to_dict()
    for q in ins.itertuples():
        rr = eng.retriever.search(q.query, SearchFilters(), top_k=10)
        if not rr.hits:
            continue
        for name, sel in (("ml", eng.selector), ("heuristic", rule)):
            top = sel.rank(df, rr.hits, eng.rc_stats).iloc[0]
            fb[name].append({"pattern_ok": rc_pattern.get(top["root_cause_id"]) == q.expected_pattern_id, "p": float(top["score"])})
    results["fallback"] = {"selector": "ml" if eng.selector.is_ml else "heuristic (no trained model)",
                           "training": eng.selector.meta.get("cv_selection_accuracy"),
                           "training_heuristic": eng.selector.meta.get("heuristic_selection_accuracy"),
                           **{k: {"pattern_accuracy": round(float(np.mean([r["pattern_ok"] for r in v])), 3), "n": len(v)}
                              for k, v in fb.items() if v}}

    # ---------------- 6. Rex: language understanding + simulated troubleshooting conversations
    from app.assistant.rex_nlu import RexNLU
    from app.assistant.rex_nlu import evaluate as eval_rex_nlu
    from app.evaluation.rex_eval import evaluate as eval_rex
    results["rex_nlu"] = eval_rex_nlu(RexNLU(s.models_dir))
    results["rex_conversations"] = eval_rex(eng, ins)

    # ---------------- 7. scorecard (quality gates)
    results["scorecard"] = scorecard(results)

    out_dir = ROOT_DIR / "reports"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "eval_results.json").write_text(json.dumps(results, indent=2, default=str))
    (out_dir / "eval_report.md").write_text(render_md(results), encoding="utf-8")
    return results


GATES = [  # (name, path into results, comparator, target)
    ("Retrieval Hit@1", ("retrieval_ablation", "Hybrid + rerank + expansion", "hit@1"), ">=", 0.90),
    ("Retrieval Hit@5", ("retrieval_ablation", "Hybrid + rerank + expansion", "hit@5"), ">=", 0.95),
    ("Retrieval p95 latency (ms)", ("retrieval_ablation", "Hybrid + rerank + expansion", "latency_p95_ms"), "<=", 1500),
    ("Out-of-scope refusal rate", ("ood", "ood_refusal_rate"), ">=", 0.95),
    ("False refusal rate", ("ood", "false_refusal_rate"), "<=", 0.05),
    ("Triage category accuracy (unseen)", ("triage_unseen_queries", "category_accuracy"), ">=", 0.80),
    ("Grounded answers", ("generation", "grounded_rate"), ">=", 0.95),
    ("Citation coverage", ("generation", "citation_coverage"), ">=", 0.90),
    ("ML fallback correct pattern", ("fallback", "ml", "pattern_accuracy"), ">=", 0.90),
    ("Rex intent accuracy", ("rex_nlu", "accuracy"), ">=", 0.85),
    ("Rex conversations resolved", ("rex_conversations", "resolution_rate"), ">=", 0.90),
]


def scorecard(r: dict) -> dict:
    rows = []
    for name, path, op, target in GATES:
        v = r
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        if v is None:
            rows.append({"gate": name, "value": None, "target": f"{op} {target}", "passed": None})
            continue
        ok = v >= target if op == ">=" else v <= target
        rows.append({"gate": name, "value": v, "target": f"{op} {target}", "passed": bool(ok)})
    scored = [x for x in rows if x["passed"] is not None]
    return {"gates": rows, "passed": sum(x["passed"] for x in scored), "total": len(scored),
            "all_passed": all(x["passed"] for x in scored)}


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
    if "fallback" in r:
        f = r["fallback"]
        L += ["\n## 5. ML fallback (level 3 - no LLM available)\n",
              f"Selector in use: **{f['selector']}**. On the unseen hand-written queries the served fix belongs to the correct failure "
              f"pattern **{f.get('ml', {}).get('pattern_accuracy')}** of the time with the ML selector vs "
              f"**{f.get('heuristic', {}).get('pattern_accuracy')}** with the hand-written rule.",
              f"Training (exact root cause, grouped 5-fold CV): {f.get('training')} vs rule {f.get('training_heuristic')}."]
    if "rex_nlu" in r:
        c, rc = r["rex_nlu"], r.get("rex_conversations") or {}
        L += ["\n## 6. Rex - the troubleshooting chat\n",
              f"**Understanding:** intent accuracy **{c['accuracy']}** on {c['n_test']} held-out phrasings ({c['intents']} intents, "
              f"{c['n_train']} training phrasings).",
              f"\n**Simulated conversations** ({rc.get('n')} eval queries; the simulated engineer answers fact questions with *not sure* "
              f"and reports a step as working only on the true failure pattern): resolved **{rc.get('resolution_rate')}**, first cause "
              f"right **{rc.get('first_cause_accuracy')}**, {rc.get('mean_steps_to_resolution')} steps to resolution on average, "
              f"{rc.get('mean_questions')} clarifying questions per conversation; outcomes {rc.get('outcomes')}."]
        if c["errors"]:
            L += ["", "| Text | Expected | Predicted |", "|---|---|---|"] + [f"| {e['text']} | {e['gold']} | {e['pred']} |" for e in c["errors"]]
    if "scorecard" in r:
        sc = r["scorecard"]
        L += [f"\n## 7. Scorecard - {sc['passed']}/{sc['total']} quality gates passed\n", "| Gate | Value | Target | Result |", "|---|---|---|---|"]
        L += [f"| {g['gate']} | {g['value']} | {g['target']} | {'PASS' if g['passed'] else ('n/a' if g['passed'] is None else 'FAIL')} |"
              for g in sc["gates"]]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-generation", action="store_true")
    ap.add_argument("--judge", action="store_true", help="use the LLM validator as judge (needs API key)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--gate", action="store_true", help="exit 1 if any quality gate fails (CI)")
    a = ap.parse_args()
    res = run(a.no_generation, a.judge, a.limit)
    print(json.dumps({k: res[k] for k in ("retrieval_ablation", "ood", "triage_unseen_queries")}, indent=2))
    if "generation" in res:
        print(json.dumps(res["generation"], indent=2))
    sc = res["scorecard"]
    print(f"\nScorecard: {sc['passed']}/{sc['total']} quality gates passed")
    for g in sc["gates"]:
        print(f"  {'PASS' if g['passed'] else ('n/a ' if g['passed'] is None else 'FAIL')}  {g['gate']}: {g['value']} (target {g['target']})")
    if a.gate and not sc["all_passed"]:
        raise SystemExit(1)
