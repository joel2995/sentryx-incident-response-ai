"""LangSmith evaluation: the 64 hand-written evaluation queries as a LangSmith dataset, and the retrieval pipeline
as an experiment scored per question (Hit@1, Hit@5, correct refusal) - so every retrieval/prompt change can be
compared side by side in the LangSmith UI.

  python -m app.evaluation.langsmith_eval                          # hybrid + rerank + expansion (production setting)
  python -m app.evaluation.langsmith_eval --no-rerank --prefix bm25+dense

Needs LANGSMITH_API_KEY (tracing does not have to be on). The local harness (app/evaluation/run_eval.py) remains the
CI gate; this mirrors it into LangSmith.
"""
import argparse
import os

import pandas as pd

from app.core.config import get_settings
from app.schemas.models import SearchFilters, SearchOptions

DATASET = "incident-kb-eval-queries"


def examples_from_csv(path) -> list[dict]:
    df = pd.read_csv(path, keep_default_na=False)
    none = lambda v: None if v in ("", "NONE") else v  # noqa: E731 - out-of-scope rows are marked NONE
    return [{"inputs": {"query": r.query}, "outputs": {"expected_pattern_id": none(r.expected_pattern_id),
                                                       "expected_category": none(r.expected_category),
                                                       "query_type": r.query_type},
             "metadata": {"query_id": r.query_id}} for r in df.itertuples()]


# ---------------------------------------------------------------- evaluators (outputs vs reference_outputs)
def hit_at_1(outputs: dict, reference_outputs: dict) -> dict:
    exp = reference_outputs.get("expected_pattern_id")
    return {"key": "hit@1", "score": None if not exp else float(outputs["patterns"][:1] == [exp])}


def hit_at_5(outputs: dict, reference_outputs: dict) -> dict:
    exp = reference_outputs.get("expected_pattern_id")
    return {"key": "hit@5", "score": None if not exp else float(exp in outputs["patterns"][:5])}


def correct_refusal(outputs: dict, reference_outputs: dict) -> dict:
    """Out-of-scope questions must be refused; in-scope ones must not be."""
    should_refuse = not reference_outputs.get("expected_pattern_id")
    return {"key": "correct_refusal", "score": float(outputs["in_scope"] != should_refuse)}


def make_target(engine, options: SearchOptions):
    def target(inputs: dict) -> dict:
        r = engine.search(inputs["query"], SearchFilters(), 5, options, log_query=False)
        return {"patterns": [h.pattern_id for h in r.results], "incident_ids": [h.incident_id for h in r.results],
                "confidence": r.confidence, "in_scope": r.in_scope}
    return target


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefix", default="hybrid+rerank+expansion", help="experiment name prefix")
    ap.add_argument("--no-rerank", action="store_true")
    ap.add_argument("--no-expansion", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    key = s.langsmith_api_key.get_secret_value().strip()
    if not key:
        raise SystemExit("Set LANGSMITH_API_KEY in .env (free account at https://smith.langchain.com).")
    os.environ.update({"LANGSMITH_API_KEY": key, "LANGSMITH_ENDPOINT": s.langsmith_endpoint})

    from langsmith import Client
    from langsmith.evaluation import evaluate

    from app.engine import get_engine

    client = Client()
    if not client.has_dataset(dataset_name=DATASET):
        ds = client.create_dataset(DATASET, description="64 hand-written incident queries (paraphrases, error codes, "
                                                        "brief samples, out-of-scope/injection) with expected failure pattern")
        client.create_examples(dataset_id=ds.id, examples=examples_from_csv(s.eval_path))
    options = SearchOptions(use_rerank=not a.no_rerank, expand=not a.no_expansion)
    res = evaluate(make_target(get_engine(), options), data=DATASET, evaluators=[hit_at_1, hit_at_5, correct_refusal],
                   experiment_prefix=a.prefix, max_concurrency=2,
                   metadata={"rerank": options.use_rerank, "expansion": options.expand, "embedding": s.embedding_model,
                             "reranker": s.reranker_model, "ood_threshold": s.ood_threshold})
    print(f"experiment: {res.experiment_name} - open it in LangSmith under dataset '{DATASET}'")


if __name__ == "__main__":
    main()
