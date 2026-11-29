"""Data-engineering pipeline for the raw ServiceNow ITSM export (46,606 tickets).

    Extract -> Profile -> Clean -> Validate (data-quality checks) -> Load (SQLite warehouse) -> Calibrate

The raw file has no free text, so it is not searchable as a knowledge base. Its role is to supply real-world
statistics (priority mix, heavy-tailed resolution times, reopen / reassignment rates) that calibrate the synthetic
knowledge base, and to demonstrate a reproducible cleaning pipeline with explicit quality gates.

Run:  python -m pipelines.itsm_etl  [--raw data/raw/external/ITSM_data.csv]
Out:  storage/warehouse.db  (tables: itsm_clean, dq_checks, profile, calibration)
      data/processed/itsm_calibration.json, reports/data_quality_itsm.md
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW_DEFAULT = ROOT / "data/raw/external/ITSM_data.csv"
WAREHOUSE = ROOT / "storage/warehouse.db"
DUTCH = {"Omgeving": "Environment", "Overig": "Other", "Kwaliteit van de output": "Output quality",
         "MigratieDummy": "Migration placeholder"}
TIME_COLS = ["Open_Time", "Reopen_Time", "Resolved_Time", "Close_Time"]


# ---------------------------------------------------------------- extract + profile
def extract(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, low_memory=False, dtype=str)


def profile(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"column": df.columns, "non_null": df.notna().sum().values,
                         "null_pct": (df.isna().mean() * 100).round(2).values, "distinct": df.nunique().values,
                         "example": [df[c].dropna().iloc[0] if df[c].notna().any() else None for c in df.columns]})


# ---------------------------------------------------------------- clean
def parse_mixed_dates(s: pd.Series) -> pd.Series:
    """The export mixes 'M/D/YYYY H:MM' and 'DD-MM-YYYY HH:MM'. Parse each format explicitly (no guessing)."""
    s = s.astype("string")
    us = pd.to_datetime(s.where(s.str.contains("/", na=False)), format="%m/%d/%Y %H:%M", errors="coerce")
    eu = pd.to_datetime(s.where(s.str.contains("-", na=False)), format="%d-%m-%Y %H:%M", errors="coerce")
    return us.fillna(eu)


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    log: dict = {"rows_in": len(raw)}
    df = raw.copy()
    df.columns = [c.strip().lower() for c in df.columns]
    for c in df.columns:
        df[c] = df[c].str.strip()

    before = len(df)
    df = df.drop_duplicates(subset=["incident_id"])
    log["duplicate_ids_removed"] = before - len(df)

    for c in (t.lower() for t in TIME_COLS):
        df[c] = parse_mixed_dates(df[c])
    log["unparsed_open_time"] = int(df["open_time"].isna().sum())

    # impact / urgency / priority: 'NS' = not set; '5 - Very Low' = inconsistent label
    df["impact"] = pd.to_numeric(df["impact"].replace("NS", np.nan), errors="coerce")
    df["urgency"] = pd.to_numeric(df["urgency"].str.extract(r"^(\d)")[0], errors="coerce")
    df["priority"] = pd.to_numeric(df["priority"], errors="coerce")
    log["impact_not_set"] = int(df["impact"].isna().sum())
    missing_p = df["priority"].isna() & df["urgency"].notna()
    df.loc[missing_p, "priority"] = df.loc[missing_p, "urgency"]  # ITSM convention: priority tracks urgency when impact unset
    log["priority_imputed_from_urgency"] = int(missing_p.sum())

    for c in ("no_of_reassignments", "no_of_related_interactions", "no_of_related_incidents", "no_of_related_changes"):
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Handle_Time_hrs is corrupted by Indian-style digit grouping ("3,87,16,91,111") -> unrecoverable; recompute instead
    log["handle_time_corrupted"] = int(df["handle_time_hrs"].str.count(",").gt(1).sum())
    df = df.drop(columns=["handle_time_hrs"])
    bad_close = df["close_time"] < df["open_time"]
    log["close_before_open_nulled"] = int(bad_close.sum())
    df.loc[bad_close, "close_time"] = pd.NaT
    df["resolution_hrs"] = (df["resolved_time"] - df["open_time"]).dt.total_seconds() / 3600
    neg = df["resolution_hrs"] < 0
    log["negative_durations_nulled"] = int(neg.sum())
    df.loc[neg, "resolution_hrs"] = np.nan
    p99 = df["resolution_hrs"].quantile(0.99)
    df["resolution_outlier"] = df["resolution_hrs"] > p99
    log["resolution_outliers_flagged_gt_p99"] = int(df["resolution_outlier"].sum())

    for c in ("ci_subcat", "closure_code", "category", "ci_cat"):
        df[c] = df[c].replace(DUTCH)
    log["dutch_labels_translated"] = int(raw[["CI_Subcat", "Closure_Code"]].isin(DUTCH.keys()).sum().sum())
    df["reopened"] = df["reopen_time"].notna()
    df["status"] = df["status"].str.lower()
    log["rows_out"] = len(df)
    return df, log


# ---------------------------------------------------------------- validate
def validate(df: pd.DataFrame) -> list[dict]:
    checks = [
        ("incident_id is unique", df["incident_id"].is_unique),
        ("open_time parsed for 100% of rows", df["open_time"].notna().all()),
        ("no negative resolution durations remain", not (df["resolution_hrs"] < 0).any()),
        ("priority in 1..5 where present", df["priority"].dropna().between(1, 5).all()),
        ("impact in 1..5 where present", df["impact"].dropna().between(1, 5).all()),
        ("reassignments >= 0", (df["no_of_reassignments"].dropna() >= 0).all()),
        ("closed_time >= open_time", (df["close_time"].dropna() >= df.loc[df["close_time"].notna(), "open_time"]).all()),
        (">= 85% rows have a valid resolution time", df["resolution_hrs"].notna().mean() >= 0.85),
    ]
    return [{"check": n, "passed": bool(ok)} for n, ok in checks]


# ---------------------------------------------------------------- calibrate
def calibrate(df: pd.DataFrame) -> dict:
    r = df[df["resolution_hrs"].notna()]
    by_p = r.groupby("priority")["resolution_hrs"]
    return {
        "source": "ITSM_data.csv (ServiceNow export, cleaned)", "rows": int(len(df)),
        "priority_mix": df["priority"].value_counts(normalize=True).sort_index().round(4).to_dict(),
        "resolution_hrs_median_by_priority": by_p.median().round(2).to_dict(),
        "resolution_hrs_p90_by_priority": by_p.quantile(0.9).round(1).to_dict(),
        "resolution_hrs_mean_vs_median": {"mean": round(float(r["resolution_hrs"].mean()), 1),
                                          "median": round(float(r["resolution_hrs"].median()), 1)},
        "reopen_rate": round(float(df["reopened"].mean()), 4),
        "reassignments": {"mean": round(float(df["no_of_reassignments"].mean()), 3),
                          "p90": float(df["no_of_reassignments"].quantile(0.9)), "max": float(df["no_of_reassignments"].max())},
        "top_closure_codes": df["closure_code"].value_counts(normalize=True).head(6).round(3).to_dict(),
        "open_hour_profile": df["open_time"].dt.hour.value_counts(normalize=True).sort_index().round(4).to_dict(),
    }


def kb_comparison(cal: dict) -> dict:
    """Does the synthetic KB behave like the real data on the process metrics we calibrated?"""
    kb = pd.read_csv(ROOT / "data/processed/incident_kb_1000.csv")
    return {"reopen_rate": {"real": cal["reopen_rate"], "kb": round(float((kb["reopen_count"] > 0).mean()), 4)},
            "resolution_heavy_tail_mean_over_median": {
                "real": round(cal["resolution_hrs_mean_vs_median"]["mean"] / cal["resolution_hrs_mean_vs_median"]["median"], 1),
                "kb": round(float(kb["resolution_time_hrs"].mean() / kb["resolution_time_hrs"].median()), 1)},
            "low_priority_share": {"real_p4_p5": round(cal["priority_mix"].get(4.0, 0) + cal["priority_mix"].get(5.0, 0), 3),
                                   "kb_p3_p4": round(float(kb["priority"].isin(["P3", "P4"]).mean()), 3)}}


# ---------------------------------------------------------------- load
def load(df: pd.DataFrame, checks: list[dict], prof: pd.DataFrame, cal: dict) -> None:
    WAREHOUSE.parent.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for c in (t.lower() for t in TIME_COLS):
        out[c] = out[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(WAREHOUSE) as con:
        out.to_sql("itsm_clean", con, if_exists="replace", index=False)
        pd.DataFrame(checks).to_sql("dq_checks", con, if_exists="replace", index=False)
        prof.astype(str).to_sql("profile", con, if_exists="replace", index=False)
        pd.DataFrame([{"key": k, "value": json.dumps(v)} for k, v in cal.items()]).to_sql("calibration", con, if_exists="replace", index=False)
        con.execute("CREATE INDEX IF NOT EXISTS ix_itsm_priority ON itsm_clean(priority)")


def report(log: dict, checks: list[dict], cal: dict, comp: dict, prof: pd.DataFrame) -> str:
    L = [f"# Data Quality Report - ITSM ServiceNow export\n\nGenerated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} by `pipelines/itsm_etl.py`.\n",
         "## Cleaning log\n", "| Step | Count |", "|---|---|"] + [f"| {k.replace('_', ' ')} | {v:,} |" for k, v in log.items()]
    L += ["\n## Quality gates\n", "| Check | Result |", "|---|---|"] + [f"| {c['check']} | {'PASS' if c['passed'] else 'FAIL'} |" for c in checks]
    L += ["\n## Calibration statistics (used to shape the synthetic knowledge base)\n", "```json", json.dumps(cal, indent=2, default=str), "```",
          "\n## Synthetic KB vs real data\n", "```json", json.dumps(comp, indent=2), "```",
          "\n## Column profile (raw)\n", "| Column | Null % | Distinct | Example |", "|---|---|---|---|"]
    L += [f"| {r.column} | {r.null_pct} | {r.distinct} | {str(r.example)[:40]} |" for r in prof.itertuples()]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=RAW_DEFAULT)
    a = ap.parse_args()
    if not a.raw.exists():
        print(f"Raw file not found: {a.raw}\nExtract ITSM_data.csv from ITSM-Incident-Management-master.zip into data/raw/external/")
        return 1
    raw = extract(a.raw)
    prof = profile(raw)
    df, log = clean(raw)
    checks = validate(df)
    cal = calibrate(df)
    comp = kb_comparison(cal)
    load(df, checks, prof, cal)
    (ROOT / "data/processed/itsm_calibration.json").write_text(json.dumps({"calibration": cal, "kb_comparison": comp}, indent=2, default=str))
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports/data_quality_itsm.md").write_text(report(log, checks, cal, comp, prof), encoding="utf-8")
    failed = [c["check"] for c in checks if not c["passed"]]
    print(json.dumps({"cleaning": log, "quality_gates_failed": failed, "kb_comparison": comp}, indent=2, default=str))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
