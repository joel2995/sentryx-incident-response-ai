"""Classic-ML models: triage classifiers, resolution-time quantile regression, SLA-breach risk.

Leakage policy: models only use information available when a ticket is OPENED
(text, category, priority, environment, CI, region, channel, time). reassignment_count,
reopen_count, closure_code etc. are post-hoc and excluded.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, f1_score, mean_absolute_error, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import OneHotEncoder

SLA_TARGET_H = {"P1": 4, "P2": 8, "P3": 24, "P4": 72}
TAB_FEATURES = ["category", "priority", "support_tier", "environment", "region", "ci_type", "contact_type"]


def itil_priority(impact: int, urgency: int) -> str:
    return {2: "P1", 3: "P2", 4: "P3"}.get(impact + urgency, "P4")


def triage_text(df: pd.DataFrame) -> pd.Series:
    # description + error = what a user/monitoring would supply at open time (title excluded: it names the pattern)
    return (df["description"] + " " + df["error_message"] + " env_" + df["environment"].str.lower())


def _text_clf(C=6.0) -> Pipeline:
    return Pipeline([
        ("feats", FeatureUnion([
            ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1, stop_words="english")),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        ])),
        ("clf", LogisticRegression(C=C, max_iter=3000, class_weight="balanced")),
    ])


def _tab_features(df: pd.DataFrame) -> pd.DataFrame:
    x = df[TAB_FEATURES].copy()
    x["hour"] = df["opened_at"].dt.hour
    x["weekday"] = df["opened_at"].dt.weekday
    return x


def _tab_pre() -> ColumnTransformer:
    return ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), TAB_FEATURES)], remainder="passthrough")


def _strata(y: pd.Series):
    """Stratify only when every class has >= 2 examples (a single learned article can introduce a new class)."""
    return y if y.value_counts().min() >= 2 else None


def train_all(df: pd.DataFrame, out_dir: Path, seed: int = 42) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics: dict = {}
    text = triage_text(df)

    # ---------------- triage classifiers (stratified hold-out for metrics, then refit on all data)
    for target in ("category", "assignment_group", "impact", "urgency"):
        y = df[target].astype(str)
        xtr, xte, ytr, yte = train_test_split(text, y, test_size=0.2, random_state=seed, stratify=_strata(y))
        m = _text_clf().fit(xtr, ytr)
        pred = m.predict(xte)
        metrics[target] = {"accuracy": round(accuracy_score(yte, pred), 3),
                           "macro_f1": round(f1_score(yte, pred, average="macro"), 3), "n_test": len(yte)}
        joblib.dump(_text_clf().fit(text, y), out_dir / f"triage_{target}.joblib")

    # priority via ITIL matrix from predicted impact/urgency (hold-out evaluation)
    idx_tr, idx_te = train_test_split(np.arange(len(df)), test_size=0.2, random_state=seed, stratify=_strata(df["priority"]))
    mi = _text_clf().fit(text.iloc[idx_tr], df["impact"].iloc[idx_tr].astype(str))
    mu = _text_clf().fit(text.iloc[idx_tr], df["urgency"].iloc[idx_tr].astype(str))
    pi, pu = mi.predict(text.iloc[idx_te]).astype(int), mu.predict(text.iloc[idx_te]).astype(int)
    pp = [itil_priority(a, b) for a, b in zip(pi, pu)]
    yt = df["priority"].iloc[idx_te].tolist()
    hi_true = [p in ("P1", "P2") for p in yt]
    hi_pred = [p in ("P1", "P2") for p in pp]
    metrics["priority"] = {"accuracy": round(accuracy_score(yt, pp), 3), "macro_f1": round(f1_score(yt, pp, average="macro"), 3),
                           "p1_p2_recall": round(sum(a and b for a, b in zip(hi_true, hi_pred)) / max(1, sum(hi_true)), 3),
                           "note": "impact/urgency are only partly inferable from text; P1/P2 recall matters most"}

    # ---------------- resolution time (quantile GBM on log hours) + SLA breach risk, time-based split
    d = df.sort_values("opened_at").reset_index(drop=True)
    x, ylog = _tab_features(d), np.log1p(d["resolution_time_hrs"])
    cut = int(len(d) * 0.8)
    models = {}
    for q in (0.5, 0.9):
        pipe = Pipeline([("pre", _tab_pre()), ("gbr", GradientBoostingRegressor(loss="quantile", alpha=q, n_estimators=250,
                                                                              max_depth=3, learning_rate=0.05, random_state=seed))])
        pipe.fit(x.iloc[:cut], ylog.iloc[:cut])
        models[q] = pipe
    p50 = np.expm1(models[0.5].predict(x.iloc[cut:]))
    p90 = np.expm1(models[0.9].predict(x.iloc[cut:]))
    ytrue = d["resolution_time_hrs"].iloc[cut:].to_numpy()
    base = np.full_like(ytrue, np.median(d["resolution_time_hrs"].iloc[:cut]))
    metrics["resolution_time"] = {"mae_p50_hrs": round(mean_absolute_error(ytrue, p50), 2),
                                  "mae_baseline_global_median_hrs": round(mean_absolute_error(ytrue, base), 2),
                                  "p90_coverage": round(float(np.mean(ytrue <= p90)), 3), "n_test": len(ytrue),
                                  "split": "time-based (last 20% by opened_at)"}
    for q, m in models.items():
        m.fit(x, ylog)
        joblib.dump(m, out_dir / f"restime_q{int(q * 100)}.joblib")

    ysla = (~d["made_sla"].astype(bool)).astype(int)
    sla = Pipeline([("pre", _tab_pre()), ("gbc", GradientBoostingClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, random_state=seed))])
    sla.fit(x.iloc[:cut], ysla.iloc[:cut])
    prob = sla.predict_proba(x.iloc[cut:])[:, 1]
    metrics["sla_breach"] = {"roc_auc": round(roc_auc_score(ysla.iloc[cut:], prob), 3),
                             "brier": round(brier_score_loss(ysla.iloc[cut:], prob), 3),
                             "base_rate": round(float(ysla.mean()), 3)}
    joblib.dump(sla.fit(x, ysla), out_dir / "sla_risk.joblib")

    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    return metrics


class ModelBundle:
    def __init__(self, model_dir: Path):
        self.ok = (model_dir / "triage_category.joblib").exists()
        if not self.ok:
            return
        load = lambda n: joblib.load(model_dir / n)  # noqa: E731
        self.category = load("triage_category.joblib")
        self.group = load("triage_assignment_group.joblib")
        self.impact = load("triage_impact.joblib")
        self.urgency = load("triage_urgency.joblib")
        self.p50 = load("restime_q50.joblib")
        self.p90 = load("restime_q90.joblib")
        self.sla = load("sla_risk.joblib")
        mp = model_dir / "metrics.json"
        self.metrics = json.loads(mp.read_text()) if mp.exists() else {}

    @staticmethod
    def proba(model: Pipeline, text: str) -> dict[str, float]:
        p = model.predict_proba([text])[0]
        return dict(zip(model.classes_, (float(v) for v in p)))

    def time_and_risk(self, row: dict) -> tuple[float, float, float]:
        x = pd.DataFrame([row])
        x["opened_at"] = pd.to_datetime(x["opened_at"])
        feats = _tab_features(x)
        p50 = float(np.expm1(self.p50.predict(feats))[0])
        p90 = max(p50, float(np.expm1(self.p90.predict(feats))[0]))
        risk = float(self.sla.predict_proba(feats)[0, 1])
        return round(p50, 1), round(p90, 1), round(risk, 3)
