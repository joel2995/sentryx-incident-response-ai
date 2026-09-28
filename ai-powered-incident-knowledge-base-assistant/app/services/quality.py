"""Fix-accuracy assessment and resolution validation (rules + optional LLM judge)."""
import json
import re
from collections import Counter

import pandas as pd

from app.llm.openrouter_client import LLMUnavailable, OpenRouterClient, parse_json
from app.llm.prompts import VALIDATE_SYSTEM, VALIDATE_USER
from app.retrieval.hybrid import Hit
from app.schemas.models import FixAssessment, ResolutionSuggestion, ValidationReport

UNSAFE = {
    r"\bdrop (table|database)\b|\btruncate table\b": "destructive database command",
    r"\brm -rf\b|\bdel /s\b|\bformat [a-z]:": "destructive file-system command",
    r"disabl\w* (the )?(firewall|mfa|antivirus|edr|ssl|tls|authentication)": "disables a security control",
    r"chmod 777|grant all privileges": "over-broad permissions",
}
INC_ID = re.compile(r"INC-\d+")


def root_cause_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Historical success of each root cause: SLA met and not reopened."""
    g = df.groupby("root_cause_id").agg(n=("incident_id", "size"), sla=("made_sla", "mean"), reopen=("reopen_count", "mean"))
    g["success"] = 0.6 * g["sla"] + 0.4 * (1 - g["reopen"].clip(0, 1))
    return g


def assess_fix(hits: list[Hit], df: pd.DataFrame, rc_stats: pd.DataFrame, validation: ValidationReport | None,
               fix_feedback: dict[str, float] | None = None) -> FixAssessment:
    """score = 0.35 similarity + 0.25 historical success + 0.20 consensus + 0.20 validation (+ user outcome adj.)"""
    if not hits:
        return FixAssessment(score=0.0, label="low", components={})
    top = hits[0]
    sim = top.final if top.rerank is not None else (top.dense_sim or 0.0)
    rc_top = df.at[top.row, "root_cause_id"]
    hist = float(rc_stats.loc[rc_top, "success"]) if rc_top in rc_stats.index else 0.5
    rcs = [df.at[h.row, "root_cause_id"] for h in hits]
    consensus = Counter(rcs)[rc_top] / len(rcs)
    val = 0.5 if validation is None else (0.4 * float(validation.grounded) + 0.4 * validation.citation_coverage
                                           + 0.2 * float(not validation.safety_flags))
    comp = {"similarity": round(min(sim, 1.0), 3), "historical_success": round(hist, 3),
            "consensus": round(consensus, 3), "validation": round(val, 3)}
    score = 0.35 * comp["similarity"] + 0.25 * hist + 0.20 * consensus + 0.20 * val
    if fix_feedback and rc_top in fix_feedback:  # learned from "did this fix work?" feedback
        comp["user_outcome_adj"] = round(fix_feedback[rc_top], 3)
        score += 0.15 * fix_feedback[rc_top]
    score = max(0.0, min(1.0, score))
    return FixAssessment(score=round(score, 3), label="high" if score >= 0.7 else "medium" if score >= 0.5 else "low", components=comp)


def validate_rules(sug: ResolutionSuggestion, retrieved_ids: set[str]) -> ValidationReport:
    cited = {c for st in sug.steps for c in st.citations}
    invalid = sorted(c for c in cited if c not in retrieved_ids)
    with_cite = sum(1 for st in sug.steps if any(c in retrieved_ids for c in st.citations))
    coverage = with_cite / len(sug.steps) if sug.steps else 0.0
    text = " ".join([sug.summary, sug.workaround or ""] + [s.action for s in sug.steps]).lower()
    flags = [label for pat, label in UNSAFE.items() if re.search(pat, text)]
    grounded = bool(sug.steps) and not invalid and coverage >= 0.8
    return ValidationReport(grounded=grounded, citation_coverage=round(coverage, 3), invalid_citations=invalid,
                            safety_flags=flags, method="rules")


def validate_llm(report: ValidationReport, llm: OpenRouterClient, model: str, query: str, context: str,
                 sug: ResolutionSuggestion) -> ValidationReport:
    msgs = [{"role": "system", "content": VALIDATE_SYSTEM},
            {"role": "user", "content": VALIDATE_USER.format(query=query, context=context,
                                                             resolution=json.dumps(sug.model_dump(), indent=1))}]
    try:
        out = parse_json(llm.complete(msgs, models=[model, *llm.s.fallback_models], max_tokens=400).text)
    except (LLMUnavailable, ValueError):
        return report
    report.llm_verdict = str(out.get("verdict", "")).lower() or None
    report.unsupported_claims = [str(x) for x in out.get("unsupported_claims", [])][:5]
    report.safety_flags = sorted(set(report.safety_flags) | {str(x) for x in out.get("safety_concerns", [])[:3]})
    report.grounded = report.grounded and report.llm_verdict != "fail"
    report.method = "rules+llm"
    return report
