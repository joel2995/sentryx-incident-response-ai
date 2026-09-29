"""Warehouse analytics: optimised SQLite SQL + a scikit-learn model over the 46,606 real ServiceNow tickets.

  python -m pipelines.analytics            (run pipelines.itsm_etl first)

Why SQLite and not Spark: the data is 46,606 rows (~10 MB). One SQLite file answers every query below in
milliseconds; a Spark cluster would add a JVM, Hadoop binaries and minutes of start-up for no gain. The SQL is
standard (CTEs, window functions), so it ports unchanged to Postgres or a warehouse if the data grows.

Stages
  1. Model   derive an analytics-ready fact table (`itsm_fact`) with pre-computed columns (month, hour, weekday,
             reassignment bucket) so queries filter/group on plain indexed columns instead of evaluating functions
  2. Tune    covering indexes for each access path, ANALYZE (planner statistics), WAL + memory PRAGMAs
  3. Query   CTEs + window functions: exact medians/P90 via ROW_NUMBER, LAG, rolling AVG, RANK() OVER PARTITION,
             SUM() OVER () shares, json_extract over the Kafka sink table
  4. Prove   EXPLAIN QUERY PLAN per query (index use) and a before/after timing on the base table
  5. Learn   scikit-learn model (ML): will a ticket be long-running? (open-time features, time-based split)
  6. Load    an_* tables, data/processed/analytics.json (served by the API -> Insights page), reports/analytics_report.md
"""
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "storage/warehouse.db"
KB = ROOT / "data/processed/incident_kb_1000.csv"
OUT_JSON = ROOT / "data/processed/analytics.json"
REPORT = ROOT / "reports/analytics_report.md"
MODEL = ROOT / "storage/models/long_running.joblib"

PRAGMAS = ["PRAGMA journal_mode=WAL", "PRAGMA synchronous=NORMAL", "PRAGMA temp_store=MEMORY",
           "PRAGMA cache_size=-65536", "PRAGMA mmap_size=268435456"]

FACT = """
DROP TABLE IF EXISTS itsm_fact;
CREATE TABLE itsm_fact AS
SELECT incident_id, CAST(priority AS INTEGER) AS priority, CAST(impact AS INTEGER) AS impact, urgency,
       ci_cat, ci_subcat, category, closure_code, no_of_reassignments, reopened, resolution_hrs, open_time,
       strftime('%Y-%m', open_time)             AS open_month,
       CAST(strftime('%H', open_time) AS INTEGER) AS open_hour,
       CAST(strftime('%w', open_time) AS INTEGER) AS open_dow,
       CASE WHEN no_of_reassignments IS NULL THEN NULL
            WHEN no_of_reassignments = 0 THEN '0' WHEN no_of_reassignments = 1 THEN '1'
            WHEN no_of_reassignments <= 3 THEN '2-3' WHEN no_of_reassignments <= 7 THEN '4-7' ELSE '8+' END AS reassign_bucket
FROM itsm_clean WHERE open_time IS NOT NULL;
CREATE INDEX ix_fact_priority_res ON itsm_fact(priority, resolution_hrs);        -- covering: medians by priority
CREATE INDEX ix_fact_month        ON itsm_fact(open_month);                      -- covering: monthly trend
CREATE INDEX ix_fact_ci           ON itsm_fact(ci_cat, ci_subcat, resolution_hrs, reopened);
CREATE INDEX ix_fact_reassign     ON itsm_fact(reassign_bucket, resolution_hrs);
CREATE INDEX ix_fact_closure      ON itsm_fact(closure_code);
CREATE INDEX ix_fact_load         ON itsm_fact(open_dow, open_hour);
"""

# exact median / P90 with window functions: rank rows inside each group, pick the middle / 90th row
QUERIES = {
    "priority_sla": """
        WITH ranked AS (
          SELECT priority, resolution_hrs,
                 ROW_NUMBER() OVER (PARTITION BY priority ORDER BY resolution_hrs) AS rn,
                 COUNT(*)     OVER (PARTITION BY priority)                         AS n
          FROM itsm_fact WHERE priority IS NOT NULL AND resolution_hrs IS NOT NULL),
        pct AS (
          SELECT priority, MAX(n) AS resolved,
                 ROUND(AVG(CASE WHEN rn IN ((n + 1) / 2, (n + 2) / 2) THEN resolution_hrs END), 1) AS median_resolution_hrs,
                 ROUND(MAX(CASE WHEN rn = MAX(1, CAST(0.9 * n AS INTEGER)) THEN resolution_hrs END), 1) AS p90_resolution_hrs
          FROM ranked GROUP BY priority)
        SELECT f.priority, COUNT(*) AS tickets, p.median_resolution_hrs, p.p90_resolution_hrs,
               ROUND(AVG(f.reopened), 4) AS reopen_rate, ROUND(AVG(f.no_of_reassignments), 2) AS avg_reassignments
        FROM itsm_fact f JOIN pct p USING (priority) GROUP BY f.priority ORDER BY f.priority""",
    "monthly_trend": """
        WITH m AS (SELECT open_month AS month, COUNT(*) AS tickets FROM itsm_fact GROUP BY open_month)
        SELECT month, tickets,
               ROUND(100.0 * (tickets - LAG(tickets) OVER w) / LAG(tickets) OVER w, 1)            AS mom_growth_pct,
               ROUND(AVG(tickets) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 1) AS rolling_3m_avg
        FROM m WINDOW w AS (ORDER BY month) ORDER BY month""",
    "ci_hotspots": """
        WITH c AS (SELECT ci_cat, ci_subcat, COUNT(*) AS tickets, ROUND(AVG(reopened), 4) AS reopen_rate,
                          ROUND(AVG(resolution_hrs), 1) AS mean_resolution_hrs
                   FROM itsm_fact GROUP BY ci_cat, ci_subcat),
             r AS (SELECT *, RANK() OVER (PARTITION BY ci_cat ORDER BY tickets DESC) AS rank_in_category FROM c)
        SELECT * FROM r WHERE rank_in_category <= 3 ORDER BY tickets DESC LIMIT 20""",
    "reassignment_impact": """
        WITH ranked AS (
          SELECT reassign_bucket, resolution_hrs, reopened,
                 ROW_NUMBER() OVER (PARTITION BY reassign_bucket ORDER BY resolution_hrs) AS rn,
                 COUNT(*)     OVER (PARTITION BY reassign_bucket)                         AS n
          FROM itsm_fact WHERE reassign_bucket IS NOT NULL AND resolution_hrs IS NOT NULL)
        SELECT reassign_bucket AS reassignments, MAX(n) AS tickets,
               ROUND(AVG(CASE WHEN rn IN ((n + 1) / 2, (n + 2) / 2) THEN resolution_hrs END), 1) AS median_resolution_hrs,
               ROUND(AVG(reopened), 4) AS reopen_rate
        FROM ranked GROUP BY reassign_bucket
        ORDER BY CASE reassign_bucket WHEN '0' THEN 0 WHEN '1' THEN 1 WHEN '2-3' THEN 2 WHEN '4-7' THEN 3 ELSE 4 END""",
    "closure_codes": """
        SELECT closure_code, COUNT(*) AS tickets, ROUND(1.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 4) AS share
        FROM itsm_fact GROUP BY closure_code ORDER BY tickets DESC LIMIT 8""",
    "load_heatmap": """
        SELECT open_dow AS weekday, open_hour AS hour, COUNT(*) AS tickets
        FROM itsm_fact GROUP BY open_dow, open_hour ORDER BY open_dow, open_hour""",
    "kb_root_causes": """
        SELECT category, root_cause, COUNT(*) AS incidents, ROUND(AVG(made_sla), 3) AS sla_met_rate,
               ROUND(AVG(resolution_time_hrs), 1) AS mean_resolution_hrs
        FROM kb_incidents GROUP BY category, root_cause ORDER BY incidents DESC LIMIT 15""",
}
STREAM_QUERIES = {
    "stream_event_types": "SELECT type, COUNT(*) AS events FROM stream_events GROUP BY type ORDER BY events DESC",
    "stream_alerts_by_category": """
        SELECT type, json_extract(data, '$.category') AS category, COUNT(*) AS alerts
        FROM stream_events WHERE type LIKE 'alert.%' GROUP BY type, category ORDER BY alerts DESC LIMIT 12""",
    "stream_query_quality": """
        SELECT json_extract(data, '$.mode') AS mode, COUNT(*) AS answers,
               ROUND(AVG(json_extract(data, '$.in_scope')), 3) AS in_scope_rate,
               ROUND(AVG(json_extract(data, '$.latency_ms')), 0) AS mean_latency_ms
        FROM stream_events WHERE type LIKE 'query.%' GROUP BY mode""",
}


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(WAREHOUSE)
    for p in PRAGMAS:
        con.execute(p)
    return con


def build_model_layer(con: sqlite3.Connection) -> None:
    con.executescript(FACT)
    kb = pd.read_csv(KB, usecols=["category", "priority", "root_cause", "made_sla", "reopen_count", "resolution_time_hrs"])
    kb.to_sql("kb_incidents", con, if_exists="replace", index=False)
    con.execute("CREATE INDEX IF NOT EXISTS ix_kb_cat_rc ON kb_incidents(category, root_cause)")
    con.execute("ANALYZE")  # planner statistics (sqlite_stat1) so the optimiser picks the covering indexes
    con.commit()


def plan(con: sqlite3.Connection, sql: str) -> list[str]:
    return [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]


def run_queries(con: sqlite3.Connection, queries: dict[str, str]) -> tuple[dict[str, pd.DataFrame], dict[str, dict]]:
    tables, perf = {}, {}
    for name, sql in queries.items():
        t = time.perf_counter()
        tables[name] = pd.read_sql(sql, con)
        ms = round((time.perf_counter() - t) * 1000, 1)
        p = plan(con, sql)
        perf[name] = {"ms": ms, "rows": len(tables[name]), "uses_index": any("INDEX" in x for x in p), "plan": p[:6]}
    return tables, perf


BENCHMARKS = {  # the same dashboard question, raw table (functions per row, no suitable index) vs tuned fact table
    "monthly volume": ("SELECT strftime('%Y-%m', open_time) AS m, COUNT(*) FROM itsm_clean WHERE open_time IS NOT NULL GROUP BY m",
                       "SELECT open_month, COUNT(*) FROM itsm_fact GROUP BY open_month"),
    "hour x weekday load": ("SELECT strftime('%w', open_time) AS d, strftime('%H', open_time) AS h, COUNT(*) FROM itsm_clean "
                            "WHERE open_time IS NOT NULL GROUP BY d, h",
                            "SELECT open_dow, open_hour, COUNT(*) FROM itsm_fact GROUP BY open_dow, open_hour"),
    "slow P2 tickets (> 100 h)": ("SELECT COUNT(*), AVG(resolution_hrs) FROM itsm_clean WHERE CAST(priority AS INTEGER) = 2 AND resolution_hrs > 100",
                                  "SELECT COUNT(*), AVG(resolution_hrs) FROM itsm_fact WHERE priority = 2 AND resolution_hrs > 100"),
    "CI hot-spot counts": ("SELECT ci_cat, ci_subcat, COUNT(*) FROM itsm_clean GROUP BY ci_cat, ci_subcat",
                           "SELECT ci_cat, ci_subcat, COUNT(*) FROM itsm_fact GROUP BY ci_cat, ci_subcat"),
}


def before_after(con: sqlite3.Connection) -> dict:
    """Best-of-5 timings: raw ETL table vs the analytics fact table with derived columns + covering indexes."""
    def best_of(sql, k=5):
        out = []
        for _ in range(k):
            t = time.perf_counter()
            con.execute(sql).fetchall()
            out.append((time.perf_counter() - t) * 1000)
        return round(min(out), 2)

    rows = []
    for name, (raw, tuned) in BENCHMARKS.items():
        b, a = best_of(raw), best_of(tuned)
        rows.append({"query": name, "base_table_ms": b, "tuned_ms": a, "speedup": round(b / a, 1) if a else None,
                     "tuned_plan": "; ".join(plan(con, tuned)[:2])})
    total_b, total_a = sum(r["base_table_ms"] for r in rows), sum(r["tuned_ms"] for r in rows)
    return {"benchmarks": rows, "base_table_ms": round(total_b, 1), "tuned_ms": round(total_a, 1),
            "speedup": round(total_b / total_a, 1) if total_a else None}


def cross_check(con: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> dict:
    """SQL window-function medians vs pandas exact medians on the same data."""
    df = pd.read_sql("SELECT priority, resolution_hrs FROM itsm_fact WHERE resolution_hrs IS NOT NULL", con)
    pdm = df.groupby("priority")["resolution_hrs"].median().round(1).to_dict()
    sqm = dict(zip(tables["priority_sla"]["priority"], tables["priority_sla"]["median_resolution_hrs"]))
    diff = max(abs(sqm[p] - pdm[p]) for p in pdm if p in sqm)
    return {"metric": "median resolution hours by priority", "sql": sqm, "pandas": pdm, "max_abs_diff_hrs": round(float(diff), 2)}


# ---------------------------------------------------------------- ML on the real tickets
def train_long_running(con: sqlite3.Connection) -> dict:
    """At open time, will this ticket take longer than the 75th percentile for its priority? (scikit-learn)"""
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, average_precision_score, roc_auc_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder

    d = pd.read_sql("SELECT priority, impact, urgency, ci_cat, ci_subcat, category, open_hour, open_dow, open_time, resolution_hrs "
                    "FROM itsm_fact WHERE resolution_hrs IS NOT NULL AND priority IS NOT NULL ORDER BY open_time", con)
    d["label"] = (d["resolution_hrs"] > d.groupby("priority")["resolution_hrs"].transform(lambda s: s.quantile(0.75))).astype(int)
    cats, nums = ["ci_cat", "ci_subcat", "category"], ["priority", "impact", "urgency", "open_hour", "open_dow"]
    d[cats] = d[cats].fillna("unknown")
    d[nums] = d[nums].fillna(-1)
    cut = int(len(d) * 0.8)                                   # time-based split: train on the past, test on the future
    tr, te = d.iloc[:cut], d.iloc[cut:]
    candidates = {
        "logistic_regression": Pipeline([("pre", ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), cats)],
                                                                   remainder="passthrough")),
                                         ("clf", LogisticRegression(max_iter=2000, C=0.5))]),
        "gradient_boosting": Pipeline([("pre", ColumnTransformer([("cat", OrdinalEncoder(handle_unknown="use_encoded_value",
                                                                                     unknown_value=-1), cats)], remainder="passthrough")),
                                       ("clf", HistGradientBoostingClassifier(max_iter=200, learning_rate=0.08,
                                                                              categorical_features=[0, 1, 2], random_state=42))]),
    }
    results = {}
    for name, m in candidates.items():
        m.fit(tr[cats + nums], tr["label"])
        p = m.predict_proba(te[cats + nums])[:, 1]
        results[name] = {"roc_auc": round(roc_auc_score(te["label"], p), 3), "pr_auc": round(average_precision_score(te["label"], p), 3),
                         "accuracy": round(accuracy_score(te["label"], p >= 0.5), 3)}
    best = max(results, key=lambda k: results[k]["roc_auc"])
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(candidates[best], MODEL)
    return {"task": "long-running ticket at open time (resolution > P75 of its priority)", "features": cats + nums,
            "split": "time-based 80/20", "train_rows": len(tr), "test_rows": len(te),
            "positive_rate": round(float(te["label"].mean()), 3), "baseline_accuracy": round(float(1 - te["label"].mean()), 3),
            "baseline_roc_auc": 0.5, "candidates": results, "selected": best, **results[best]}


# ---------------------------------------------------------------- output
def md_table(pdf: pd.DataFrame) -> str:
    head = ["| " + " | ".join(map(str, pdf.columns)) + " |", "|" + "---|" * len(pdf.columns)]
    return "\n".join(head + ["| " + " | ".join(str(v) for v in r) + " |" for r in pdf.itertuples(index=False)])


def write(tables: dict[str, pd.DataFrame], perf: dict, summary: dict, con: sqlite3.Connection) -> None:
    for name, pdf in tables.items():
        pdf.to_sql(f"an_{name}", con, if_exists="replace", index=False)
    con.commit()
    OUT_JSON.write_text(json.dumps({**summary, "query_performance": perf,
                                    "tables": {k: json.loads(v.to_json(orient="records")) for k, v in tables.items()}},
                                   indent=1, default=str), encoding="utf-8")
    ml, ba, cc = summary["ml"], summary["optimisation"], summary["cross_check"]
    L = ["# Warehouse analytics report", "",
         f"Generated {summary['generated_at']} by `pipelines/analytics.py` (SQLite {summary['sqlite_version']}) in {summary['seconds']} s.", "",
         "| Stage | Result |", "|---|---|",
         f"| Data | {summary['tickets']:,} real ServiceNow tickets (`itsm_fact`, {summary['fact_indexes']} covering indexes, ANALYZE statistics) |",
         f"| Optimisation | 4 dashboard queries: raw table {ba['base_table_ms']} ms → tuned fact table {ba['tuned_ms']} ms "
         f"(×{ba['speedup']} overall) |",
         f"| Cross-check | SQL window-function medians vs pandas: max difference {cc['max_abs_diff_hrs']} h |",
         f"| ML ({ml['selected']}) | ROC-AUC **{ml['roc_auc']}** (baseline 0.5), PR-AUC {ml['pr_auc']} (positive rate {ml['positive_rate']}), "
         f"accuracy {ml['accuracy']} vs always-negative {ml['baseline_accuracy']}; {ml['split']} |", "",
         "## Query performance (EXPLAIN QUERY PLAN)", "", "| Query | ms | rows | index used | plan |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['ms']} | {v['rows']} | {'yes' if v['uses_index'] else 'no'} | {'; '.join(v['plan'][:2])} |" for k, v in perf.items()]
    L += ["", "## Optimisation: raw table vs tuned fact table", "", "| Query | raw ms | tuned ms | speed-up | tuned plan |",
          "|---|---|---|---|---|"]
    L += [f"| {r['query']} | {r['base_table_ms']} | {r['tuned_ms']} | ×{r['speedup']} | {r['tuned_plan']} |" for r in ba["benchmarks"]]
    L += ["", "## Model candidates", "", "| Model | ROC-AUC | PR-AUC | Accuracy |", "|---|---|---|---|"]
    L += [f"| {k} | {v['roc_auc']} | {v['pr_auc']} | {v['accuracy']} |" for k, v in ml["candidates"].items()]
    for name, pdf in tables.items():
        L += ["", f"## {name.replace('_', ' ').capitalize()}", "", md_table(pdf.head(15))]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> int:
    t0 = time.time()
    con = connect()
    try:
        build_model_layer(con)
        tables, perf = run_queries(con, QUERIES)
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='stream_events'").fetchone():
            t2, p2 = run_queries(con, STREAM_QUERIES)       # the Kafka warehouse sink
            tables.update(t2)
            perf.update(p2)
        summary = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sqlite_version": sqlite3.sqlite_version,
                   "tickets": con.execute("SELECT COUNT(*) FROM itsm_fact").fetchone()[0],
                   "fact_indexes": con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND tbl_name='itsm_fact'").fetchone()[0],
                   "optimisation": before_after(con), "cross_check": cross_check(con, tables), "ml": train_long_running(con)}
        summary["seconds"] = round(time.time() - t0, 1)
        write(tables, perf, summary, con)
        print(json.dumps({k: summary[k] for k in ("tickets", "optimisation", "cross_check", "seconds")}, indent=1, default=str))
        print(json.dumps({k: summary["ml"][k] for k in ("selected", "roc_auc", "pr_auc", "accuracy", "baseline_accuracy")}))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
