"""Grounded resolution suggestion: retrieved incidents -> LLM (with fallback) -> validated, cited answer.
If every LLM level fails, the ML answer selector (app/services/answer_selector.py) picks the most likely root cause
among the retrieved incidents and its documented fix is served with citations (fallback level 3, no generation)."""
import re
from collections import defaultdict

import pandas as pd

from app.core.config import Settings
from app.core.guardrails import sanitize_context
from app.core.logging import get_logger
from app.llm.openrouter_client import LLMUnavailable, OpenRouterClient, parse_json
from app.llm.prompts import PROMPT_VERSION, RESOLVE_SYSTEM, RESOLVE_USER
from app.retrieval.hybrid import Hit
from app.schemas.models import LLMMeta, ResolutionStep, ResolutionSuggestion, RootCauseHypothesis

log = get_logger(__name__)
INC_ID = re.compile(r"INC-\d+")


def build_context(df: pd.DataFrame, hits: list[Hit], max_items: int = 5) -> str:
    blocks = []
    for h in hits[:max_items]:
        r = df.iloc[h.row]
        outcome = ("SLA met" if r.made_sla else "SLA missed") + (", reopened" if r.reopen_count else ", not reopened")
        steps = " ".join(f"{i}) {s}." for i, s in enumerate(r.steps_list, 1))
        blocks.append(f"[{r.incident_id}] {r.incident_title} | {r.category} | {r.priority} | {r.environment} | {outcome}\n"
                      f"Symptoms: {r.description}\nError: {r.error_message}\nRoot cause: {r.root_cause}\n"
                      f"Resolution steps: {steps}\nWorkaround: {r.workaround}")
    return sanitize_context("\n\n".join(blocks))


def root_cause_distribution(df: pd.DataFrame, hits: list[Hit]) -> list[RootCauseHypothesis]:
    weight, evidence, text = defaultdict(float), defaultdict(list), {}
    for h in hits:
        r = df.iloc[h.row]
        weight[r.root_cause_id] += max(h.final, 1e-3)
        evidence[r.root_cause_id].append(r.incident_id)
        text[r.root_cause_id] = r.root_cause
    tot = sum(weight.values()) or 1
    return [RootCauseHypothesis(root_cause=text[k], share_of_similar=round(v / tot, 3), evidence=evidence[k][:5])
            for k, v in sorted(weight.items(), key=lambda kv: -kv[1])]


class ResolutionService:
    def __init__(self, s: Settings, df: pd.DataFrame, llm: OpenRouterClient, rc_stats: pd.DataFrame, selector=None):
        from app.services.answer_selector import AnswerSelector
        self.s, self.df, self.llm, self.rc_stats = s, df, llm, rc_stats
        self.selector = selector or AnswerSelector()

    def suggest(self, query: str, hits: list[Hit], confidence: float, triage: dict | None = None
                ) -> tuple[ResolutionSuggestion, LLMMeta, str]:
        context = build_context(self.df, hits)
        rcs = root_cause_distribution(self.df, hits)
        retrieved = {self.df.at[h.row, "incident_id"] for h in hits}
        tri = {k: triage[k] for k in ("category", "priority", "assignment_group", "support_tier")} if triage else "n/a"
        msgs = [{"role": "system", "content": RESOLVE_SYSTEM},
                {"role": "user", "content": RESOLVE_USER.format(query=query, triage=tri, context=context)}]
        try:
            res = self.llm.complete(msgs, json_mode=True)
            sug = self._parse(res.text, retrieved, rcs, confidence)
            meta = LLMMeta(model_used=res.model, fallback_level=res.fallback_level, mode=res.mode, latency_ms=res.latency_ms,
                           prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens,
                           attempts=res.attempts, prompt_version=PROMPT_VERSION)
            return sug, meta, context
        except (LLMUnavailable, ValueError, KeyError, TypeError) as e:
            attempts = getattr(e, "attempts", [])
            log.warning(f"LLM resolution failed -> extractive fallback: {e}")
            meta = LLMMeta(model_used=None, fallback_level=3, mode="extractive", attempts=attempts, prompt_version=PROMPT_VERSION)
            return self.extractive(hits, rcs, confidence), meta, context

    def _parse(self, text: str, retrieved: set[str], rcs: list[RootCauseHypothesis], confidence: float) -> ResolutionSuggestion:
        d = parse_json(text)
        steps = []
        for st in d.get("steps", []) or []:
            if isinstance(st, str):
                st = {"action": st, "citations": INC_ID.findall(st)}
            cites = st.get("citations") or []
            cites = [c for x in (cites if isinstance(cites, list) else [cites]) for c in INC_ID.findall(str(x))]
            action = INC_ID.sub("", str(st.get("action", ""))).replace("[]", "").replace("()", "").strip(" ,;")
            if action:
                steps.append(ResolutionStep(action=action, citations=sorted(set(cites))))
        llm_conf = float(d.get("confidence") or 0.5)
        return ResolutionSuggestion(
            summary=str(d.get("summary", "")).strip() or "See steps below.",
            likely_root_causes=rcs[:3], steps=steps, workaround=d.get("workaround"),
            escalate=bool(d.get("escalate", False)), escalation_reason=d.get("escalation_reason"),
            confidence=round(0.5 * llm_conf + 0.5 * confidence, 3))

    def extractive(self, hits: list[Hit], rcs: list[RootCauseHypothesis], confidence: float) -> ResolutionSuggestion:
        """LLM-free answer (fallback level 3): the ML answer selector ranks the candidate root causes and the chosen
        cause's documented fix is served with citations - nothing is generated, so nothing can be invented."""
        if not hits:
            return ResolutionSuggestion(summary="Insufficient evidence in the knowledge base", escalate=True,
                                        escalation_reason="No similar historical incident found", confidence=0.0)
        ranked = self.selector.rank(self.df, hits, self.rc_stats)
        best_rc, p = ranked.at[0, "root_cause_id"], float(ranked.at[0, "score"])
        best = [h for h in hits if self.df.at[h.row, "root_cause_id"] == best_rc]
        r = self.df.iloc[best[0].row]
        cites = [self.df.at[h.row, "incident_id"] for h in best][:3]
        steps = [ResolutionStep(action=s, citations=cites) for s in r.steps_list]
        alt = [self.df.loc[self.df.root_cause_id == rc, "root_cause"].iat[0] for rc in ranked["root_cause_id"][1:3]]
        how = f"ML answer selector, p={p:.2f}" if self.selector.is_ml else "evidence-weighted rule"
        summary = (f"[LLM unavailable - {how}] {len(best)} similar past incident(s) ({', '.join(cites)}) "
                   f"were caused by: {r.root_cause}. Apply the documented fix below."
                   + (f" If it does not apply, check: {'; '.join(alt)}." if alt else ""))
        conf = round(0.5 * confidence + 0.5 * p, 3) if self.selector.is_ml else round(confidence * 0.9, 3)
        low = conf < 0.5
        return ResolutionSuggestion(summary=summary, likely_root_causes=rcs[:3], steps=steps, workaround=r.workaround,
                                    escalate=low, escalation_reason="low confidence in the selected fix" if low else None,
                                    confidence=conf)
