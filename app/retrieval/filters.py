"""Metadata filtering + self-query extraction of filters from natural language."""
import re
from datetime import timedelta

import numpy as np
import pandas as pd

from app.schemas.models import SearchFilters

CATEGORIES = ["Storage", "Application", "Security", "Performance", "Database", "Hardware", "Network",
              "Access Management", "Configuration", "Media Pipeline"]
ENVIRONMENTS = {"production": "Production", "prod": "Production", "staging": "Staging", "stage": "Staging", "dr": "DR"}
REGIONS = ["Chennai-DC", "Bangalore-DC", "Mumbai-Cloud", "Singapore-Edge", "Frankfurt-Edge", "Virginia-Cloud"]


def filter_mask(df: pd.DataFrame, f: SearchFilters) -> np.ndarray:
    m = np.ones(len(df), dtype=bool)
    for field in ("category", "subcategory", "priority", "environment", "region", "ci_type", "support_tier", "assignment_group"):
        vals = getattr(f, field)
        if vals:
            m &= df[field].isin(vals).to_numpy()
    if f.made_sla is not None:
        m &= (df["made_sla"] == f.made_sla).to_numpy()
    if f.opened_from:
        m &= (df["opened_at"] >= pd.Timestamp(f.opened_from).tz_localize(None)).to_numpy()
    if f.opened_to:
        m &= (df["opened_at"] <= pd.Timestamp(f.opened_to).tz_localize(None)).to_numpy()
    return m


def extract_filters(query: str, data_clock: pd.Timestamp) -> tuple[SearchFilters, list[str]]:
    """Conservative self-query parser: only explicit, unambiguous phrases become filters.
    Relative dates are resolved against the KB's latest incident (the data clock)."""
    q = query.lower()
    f, notes = SearchFilters(), []
    pr = sorted(set(re.findall(r"\bp([1-4])\b", q)) | set(re.findall(r"priority\s*([1-4])", q)))
    if pr:
        f.priority = [f"P{p}" for p in pr]
    for word, env in ENVIRONMENTS.items():
        if re.search(rf"\bin {word}\b|\b{word} (environment|env)\b|\bon {word}\b", q):
            f.environment = [env]
            break
    for reg in REGIONS:
        city = reg.split("-")[0].lower()
        if reg.lower() in q or re.search(rf"\bin {city}\b", q):
            f.region = [reg]
            break
    for cat in CATEGORIES:
        if re.search(rf"\b{cat.lower()} (incidents|issues|tickets|problems)\b|category[:=]\s*{cat.lower()}", q):
            f.category = [cat]
            break
    m = re.search(r"last (\d+)?\s*(day|week|month|year)s?", q)
    if m:
        n = int(m.group(1) or 1)
        days = {"day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)] * n
        f.opened_from = (data_clock - timedelta(days=days)).to_pydatetime()
        notes.append(f"'last {n} {m.group(2)}' resolved against KB data clock {data_clock.date()}")
    return f, notes


def merge_filters(explicit: SearchFilters, auto: SearchFilters) -> SearchFilters:
    """Explicit (user-selected) filters always win over auto-extracted ones."""
    merged = auto.model_dump()
    for k, v in explicit.model_dump().items():
        if v is not None:
            merged[k] = v
    return SearchFilters(**merged)
