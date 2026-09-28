import json
from pathlib import Path

import pandas as pd
import streamlit as st

from common import bar, page_setup

page_setup("Evaluation", ":material/science:")
path = Path(__file__).resolve().parents[2] / "reports" / "eval_results.json"
if not path.exists():
    st.warning("No evaluation results yet. Run `python -m app.evaluation.run_eval`.")
    st.stop()
r = json.loads(path.read_text())
st.caption(f"Generated {r['generated_at']} · {r['n_in_scope']} in-scope + {r['n_out_of_scope']} out-of-scope queries · "
           f"embeddings {r['embedding_model']} · reranker {r['reranker']} · LLM mode {r['llm_mode']}")

ab = pd.DataFrame(r["retrieval_ablation"]).T
best = ab["ndcg@10"].idxmax()
a, b, c, d = st.columns(4)
a.metric(f"Hit@1 ({best})", f"{ab.loc[best, 'hit@1']:.3f}")
b.metric("MRR@10", f"{ab.loc[best, 'mrr@10']:.3f}")
c.metric("nDCG@10", f"{ab.loc[best, 'ndcg@10']:.3f}")
d.metric("OOD refusal", f"{r['ood']['ood_refusal_rate']:.0%}", f"false refusal {r['ood']['false_refusal_rate']:.0%}", delta_color="off")

st.subheader("Retrieval ablation")
l, rr = st.columns(2, gap="large")
with l:
    st.markdown("**nDCG@10 by configuration**")
    st.plotly_chart(bar(ab["ndcg@10"].round(3).tolist(), ab.index.tolist(), horizontal=True, value_fmt="{:.3f}",
                        hover_label="nDCG@10", height=240), use_container_width=True)
with rr:
    st.markdown("**p95 latency (ms) by configuration**")
    st.plotly_chart(bar(ab["latency_p95_ms"].tolist(), ab.index.tolist(), horizontal=True, value_fmt="{:.0f} ms",
                        hover_label="p95 ms", height=240), use_container_width=True)
st.dataframe(ab.style.format("{:.3f}", subset=[c for c in ab.columns if "latency" not in c]), use_container_width=True)

st.subheader("Out-of-scope refusal: threshold sweep")
st.dataframe(pd.DataFrame(r["ood"]["sweep"]), hide_index=True, use_container_width=True)

st.subheader("Triage")
t = r["triage_unseen_queries"]
st.markdown(f"Unseen hand-written queries: category accuracy **{t['category_accuracy']:.1%}**, "
            f"assignment-group accuracy **{t['assignment_group_accuracy']:.1%}** (n={t['n']}).")
with st.expander("Hold-out model metrics"):
    st.json(r["model_holdout_metrics"])

if "generation" in r:
    st.subheader("Resolution quality")
    g = r["generation"]
    st.dataframe(pd.DataFrame([(k.replace("_", " "), v) for k, v in g.items()], columns=["metric", "value"]).astype(str),
                 hide_index=True, use_container_width=True)

st.subheader("Per-query results (Hybrid + rerank)")
st.dataframe(pd.DataFrame(r["per_query"]), hide_index=True, use_container_width=True)
