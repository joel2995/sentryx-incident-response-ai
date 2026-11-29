"""Load -> validate -> clean -> PII-scrub -> build retrieval documents.

One incident = one chunk. Incidents are short (~100-150 words incl. resolution), so splitting
would separate a symptom from its fix and hurt retrieval.
"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pydantic import ValidationError

from app.core.guardrails import mask_sensitive
from app.core.logging import get_logger
from app.schemas.models import IncidentRecord

log = get_logger(__name__)

TEXT_COLS = ["incident_title", "short_description", "description", "error_message", "root_cause",
             "resolution_summary", "resolution_steps", "workaround", "resolution_notes", "tags"]


def normalize_text(s) -> str:
    s = unicodedata.normalize("NFKC", str(s if s is not None else ""))
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def build_document(r: pd.Series) -> str:
    """Text that gets indexed. Symptoms first (what users type), then cause and fix."""
    return (f"{r.incident_title}. {r.description} Error: {r.error_message}. "
            f"Category: {r.category} / {r.subcategory}. CI: {r.ci_name} ({r.ci_type}). "
            f"Root cause: {r.root_cause}. Resolution: {r.resolution_summary}. "
            f"Steps: {r.resolution_steps.replace(' | ', '; ')}. Tags: {r.tags.replace(',', ' ')}")


@dataclass
class IngestResult:
    df: pd.DataFrame
    rejected: list[dict]
    pii_rows: int


def load_kb(path, additions_path=None) -> IngestResult:
    df = pd.read_csv(path)
    if additions_path is not None and Path(additions_path).exists():
        # keep_default_na=False: pandas would otherwise turn text such as "n/a" or "" into NaN and fail validation
        extra = pd.read_csv(additions_path, keep_default_na=False, na_values=[])
        if len(extra):
            df = pd.concat([df, extra], ignore_index=True)
    for c in TEXT_COLS:
        df[c] = df[c].fillna("").map(normalize_text)
    for c in ("opened_at", "resolved_at", "closed_at"):
        df[c] = pd.to_datetime(df[c])

    # row-level validation: bad rows are quarantined, not silently indexed
    rejected, keep = [], []
    for i, rec in enumerate(df.to_dict("records")):
        try:
            IncidentRecord.model_validate(rec)
            keep.append(i)
        except ValidationError as e:
            rejected.append({"row": i, "incident_id": rec.get("incident_id"), "errors": e.errors()[:3]})
    df = df.iloc[keep].reset_index(drop=True)

    pii_rows = 0
    for c in ("description", "resolution_notes"):
        cleaned = df[c].map(mask_sensitive)  # personal data + secrets
        pii_rows += int(cleaned.map(lambda t: bool(t[1])).sum())
        df[c] = cleaned.map(lambda t: t[0])

    df = df.drop_duplicates(subset=["incident_id"]).reset_index(drop=True)
    df["document"] = df.apply(build_document, axis=1)
    df["content_hash"] = df["document"].map(lambda d: hashlib.sha1(d.encode()).hexdigest()[:16])
    df["opened_ts"] = df["opened_at"].astype("int64") // 10**9
    df["steps_list"] = df["resolution_steps"].map(lambda s: [x.strip() for x in s.split("|") if x.strip()])
    log.info(f"KB loaded: {len(df)} rows, {len(rejected)} rejected, {pii_rows} fields PII-redacted")
    return IngestResult(df=df, rejected=rejected, pii_rows=pii_rows)
