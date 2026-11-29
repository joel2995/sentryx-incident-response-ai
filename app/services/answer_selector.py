"""ML fallback (level 3): a learned answer selector that picks which historical fix to serve when no LLM is available.

When every LLM in the chain is down (or for instant, non-generative answers), the service must still return the
right documented fix. The retrieved incidents are grouped by root cause; for each candidate root cause the model
scores "is this the cause behind the engineer's problem?" from retrieval evidence and the cause's track record.
The best candidate's documented steps are served, with citations - no text is generated, so nothing can be invented.

Features per candidate root cause (all available at query time):
  share          weighted share of the retrieved evidence (fused scores)
  count_frac     fraction of retrieved incidents with this root cause (consensus)
  best_pos       rank of its best incident (0 = top)
  max_final      best fused / reranked score
  max_rerank     best cross-encoder logit
  max_dense      best embedding cosine
  best_bm25      best keyword rank (inverse)
  hist_success   historical success of this fix (SLA met, not reopened)
  sla_rate / reopen_rate / support (how common the cause is in the KB)

Training (scripts/train_models.py): self-supervised from the knowledge base - each sampled incident's symptom text (and
error message) is a query, its own record is removed from the candidates *before* the production diversity cap is
applied (no leakage), and the label is "candidate root cause == the incident's true root cause". Model selection by
grouped cross-validation on *selection accuracy* (argmax per query), compared against the hand-written
heuristic it replaces. Evaluated on the unseen hand-written queries in run_eval.
"""
from collections import defaultdict
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from app.core.logging import get_logger

log = get_logger(__name__)
FEATURES = ["share", "count_frac", "best_pos", "max_final", "max_rerank", "max_dense", "best_bm25", "hist_success",
            "sla_rate", "reopen_rate", "support"]


def candidate_features(df: pd.DataFrame, hits: list, rc_stats: pd.DataFrame) -> pd.DataFrame:
    """One row per candidate root cause among the retrieved hits."""
    groups: dict[str, list[tuple[int, object]]] = defaultdict(list)
    for pos, h in enumerate(hits):
        groups[df.at[h.row, "root_cause_id"]].append((pos, h))
    total = sum(max(h.final, 1e-3) for h in hits) or 1.0
    n = len(hits) or 1
    rows = []
    for rc, items in groups.items():
        hs = [h for _, h in items]
        st = rc_stats.loc[rc] if rc in rc_stats.index else None
        rows.append({"root_cause_id": rc,
                     "share": sum(max(h.final, 1e-3) for h in hs) / total,
                     "count_frac": len(hs) / n,
                     "best_pos": min(p for p, _ in items) / n,
                     "max_final": max(h.final for h in hs),
                     "max_rerank": max((h.rerank for h in hs if h.rerank is not None), default=-12.0),
                     "max_dense": max((h.dense_sim for h in hs if h.dense_sim is not None), default=0.0),
                     "best_bm25": 1.0 / (1 + min((h.bm25_rank for h in hs if h.bm25_rank is not None), default=99)),
                     "hist_success": float(st["success"]) if st is not None else 0.5,
                     "sla_rate": float(st["sla"]) if st is not None else 0.5,
                     "reopen_rate": float(st["reopen"]) if st is not None else 0.0,
                     "support": float(np.log1p(st["n"])) if st is not None else 0.0})
    return pd.DataFrame(rows)


def heuristic_scores(feats: pd.DataFrame) -> np.ndarray:
    """The hand-written rule the ML model replaces: evidence share weighted by historical success."""
    return (feats["share"] * (0.5 + feats["hist_success"])).to_numpy()


class AnswerSelector:
    """Wraps the trained classifier; falls back to the heuristic when no model is trained."""

    def __init__(self, model=None, meta: dict | None = None):
        self.model, self.meta = model, meta or {}

    @property
    def is_ml(self) -> bool:
        return self.model is not None

    @classmethod
    def load(cls, path: Path) -> "AnswerSelector":
        if path.exists():
            try:
                bundle = joblib.load(path)
                return cls(bundle["model"], bundle.get("meta"))
            except Exception as e:  # noqa: BLE001
                log.warning(f"answer selector not loaded ({e}); using the heuristic")
        return cls()

    def rank(self, df: pd.DataFrame, hits: list, rc_stats: pd.DataFrame) -> pd.DataFrame:
        feats = candidate_features(df, hits, rc_stats)
        if feats.empty:
            return feats
        if self.is_ml:
            feats["score"] = self.model.predict_proba(feats[FEATURES])[:, 1]
            feats["method"] = "ml"
        else:
            h = heuristic_scores(feats)
            feats["score"] = h / (h.sum() or 1)
            feats["method"] = "heuristic"
        return feats.sort_values("score", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------- training
def build_training_set(retriever, df: pd.DataFrame, rc_stats: pd.DataFrame, per_pattern: int = 8, seed: int = 42) -> pd.DataFrame:
    """Self-supervised examples: query = an incident's symptoms (and its error message); own record removed."""
    from app.schemas.models import SearchFilters, SearchOptions

    # Retrieve WITHOUT the diversity cap, drop the query's own record, THEN apply the production cap. Removing the own
    # record after capping would leave a tell-tale gap in the true cause's hit count (label leakage).
    opt = SearchOptions(use_feedback=False, auto_filters=False, diversify=False)
    base = df[df["source"] != "ticket_learned"] if "source" in df else df
    sample = base.sample(frac=1.0, random_state=seed).groupby("pattern_id").head(per_pattern)
    rows = []
    for qid, (idx, r) in enumerate(sample.iterrows()):
        for kind, text in (("symptoms", r.description), ("error", f"{r.error_message} {r.ci_type}")):
            if not isinstance(text, str) or len(text) < 8:
                continue
            rr = retriever.search(text, SearchFilters(), top_k=30, options=opt)
            hits = retriever._diversify([h for h in rr.hits if h.row != idx], 10)
            feats = candidate_features(df, hits, rc_stats)
            if feats.empty or r.root_cause_id not in set(feats["root_cause_id"]):
                continue  # the true cause was not retrieved: no selection is possible, skip
            feats["label"] = (feats["root_cause_id"] == r.root_cause_id).astype(int)
            feats["query_id"], feats["kind"], feats["pattern_id"] = f"{qid}-{kind}", kind, r.pattern_id
            rows.append(feats)
    return pd.concat(rows, ignore_index=True)


def selection_accuracy(data: pd.DataFrame, scores: np.ndarray) -> float:
    d = data.assign(score=scores)
    top = d.loc[d.groupby("query_id")["score"].idxmax()]
    return float(top["label"].mean())


def train_selector(data: pd.DataFrame, out_path: Path, seed: int = 42) -> dict:
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    candidates = {
        "logistic_regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, C=1.0)),
        "gradient_boosting": lambda: GradientBoostingClassifier(n_estimators=150, max_depth=3, learning_rate=0.08, random_state=seed),
    }
    X, y, groups = data[FEATURES], data["label"], data["query_id"]
    cv = GroupKFold(n_splits=5)
    scores = {name: np.zeros(len(data)) for name in candidates}
    for tr, te in cv.split(X, y, groups):
        for name, make in candidates.items():
            scores[name][te] = make().fit(X.iloc[tr], y.iloc[tr]).predict_proba(X.iloc[te])[:, 1]
    cv_acc = {name: round(selection_accuracy(data, sc), 4) for name, sc in scores.items()}
    heuristic = round(selection_accuracy(data, heuristic_scores(data)), 4)
    best = max(cv_acc, key=cv_acc.get)
    model = candidates[best]().fit(X, y)
    meta = {"selected": best, "cv_selection_accuracy": cv_acc, "heuristic_selection_accuracy": heuristic,
            "queries": int(data["query_id"].nunique()), "candidate_rows": len(data), "features": FEATURES,
            "positive_rate": round(float(y.mean()), 3)}
    if best == "gradient_boosting":
        meta["feature_importance"] = {k: float(v) for k, v in sorted(zip(FEATURES, np.round(model.feature_importances_, 3)), key=lambda kv: -kv[1])}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "meta": meta}, out_path)
    return meta
