"""Root-cause analysis: statistical distribution over similar incidents + LLM 5-Whys (deterministic fallback)."""
import pandas as pd

from app.llm.openrouter_client import LLMUnavailable, OpenRouterClient, parse_json
from app.llm.prompts import RCA_SYSTEM, RCA_USER
from app.observability.tracing import traceable
from app.retrieval.hybrid import HybridRetriever
from app.schemas.models import SearchFilters, SearchOptions
from app.services.resolution import build_context, root_cause_distribution


class RCAService:
    def __init__(self, retriever: HybridRetriever, llm: OpenRouterClient, budget_s: float = 20.0):
        self.r, self.llm, self.df, self.budget_s = retriever, llm, retriever.df, budget_s

    @traceable("chain", "root_cause_analysis")
    def analyse(self, text: str, filters: SearchFilters | None = None, top_n: int = 20) -> dict:
        res = self.r.search(text, filters, top_k=top_n, options=SearchOptions(diversify=False))
        if not res.hits:
            return {"in_scope": False, "hypotheses": [], "method": "none", "warnings": res.warnings}
        dist = root_cause_distribution(self.df, res.hits)
        dist_txt = "\n".join(f"- {d.share_of_similar:.0%}: {d.root_cause} (e.g. {', '.join(d.evidence[:3])})" for d in dist[:5])
        out = {"in_scope": res.in_scope, "confidence": res.confidence, "n_similar": len(res.hits),
               "distribution": [d.model_dump() for d in dist[:5]]}
        try:
            msgs = [{"role": "system", "content": RCA_SYSTEM},
                    {"role": "user", "content": RCA_USER.format(query=text, n=len(res.hits), distribution=dist_txt,
                                                                context=build_context(self.df, res.hits, max_items=6))}]
            llm = self.llm.complete(msgs, max_tokens=900, budget_s=self.budget_s)  # interactive: fall back to statistics fast
            d = parse_json(llm.text)
            fb = self._fallback(dist, res.hits)  # statistical backstop for anything the LLM left out
            hyps = [h for h in (d.get("hypotheses") or []) if isinstance(h, dict) and h.get("root_cause")][:3]
            out.update(hypotheses=hyps or fb["hypotheses"],
                       problem_record=d.get("recommended_problem_record") or fb["problem_record"],
                       method="statistical+llm-5whys" if hyps else "statistical", model_used=llm.model)
        except (LLMUnavailable, ValueError):
            out.update(self._fallback(dist, res.hits), method="statistical")
        return out

    def _fallback(self, dist, hits) -> dict:
        hyps = []
        for d in dist[:3]:
            row = self.df[self.df["incident_id"] == d.evidence[0]].iloc[0]
            hyps.append({"root_cause": d.root_cause, "confidence": d.share_of_similar,
                         "why_chain": [f"Symptom: {row.incident_title.lower()}",
                                       f"Observed error: {row.error_message}",
                                       f"Underlying cause: {d.root_cause}"],
                         "evidence": d.evidence, "diagnostic_checks": row.steps_list[:2]})
        top = self.df[self.df["incident_id"] == dist[0].evidence[0]].iloc[0]
        recurring = int((self.df["root_cause_id"] == top.root_cause_id).sum())
        return {"hypotheses": hyps,
                "problem_record": {"title": f"Recurring: {top.root_cause}",
                                   "permanent_fix": top.steps_list[-1] if top.steps_list else top.resolution_summary,
                                   "prevention": f"{recurring} historical incidents share this root cause - raise an ITIL problem record."}}


def emerging_incidents(df: pd.DataFrame, emb, window_hours: int = 72, baseline_days: int = 60, sim: float = 0.80,
                       min_size: int = 3, now: pd.Timestamp | None = None) -> dict:
    """Detect clusters of near-identical incidents in a recent window vs. their baseline rate (possible major incident)."""
    if now is None:  # anchor to the historical incident record (see HybridRetriever.data_clock)
        hist = df[df["source"] != "ticket_learned"] if "source" in df else df
        now = (hist if len(hist) else df)["opened_at"].max()
    start = now - pd.Timedelta(hours=window_hours)
    recent = df.index[(df["opened_at"] > start) & (df["opened_at"] <= now)].to_numpy()
    clusters, used = [], set()
    for i in recent:
        if i in used:
            continue
        members = [j for j in recent if j not in used and float(emb[i] @ emb[j]) >= sim]
        if len(members) >= min_size:
            used.update(members)
            sub = df.loc[members]
            pat = sub["pattern_id"].mode().iat[0]
            base_start = start - pd.Timedelta(days=baseline_days)
            base_n = int(((df["pattern_id"] == pat) & (df["opened_at"] > base_start) & (df["opened_at"] <= start)).sum())
            expected = base_n * window_hours / (baseline_days * 24)
            clusters.append({"pattern_id": pat, "title": sub["incident_title"].mode().iat[0], "count": len(members),
                             "expected_in_window": round(expected, 2), "spike_ratio": round(len(members) / max(expected, 0.1), 1),
                             "incident_ids": sub["incident_id"].tolist(), "cis": sorted(sub["ci_name"].unique())[:8],
                             "regions": sorted(sub["region"].unique()), "first_seen": str(sub["opened_at"].min()),
                             "last_seen": str(sub["opened_at"].max()),
                             "major_incident_suspected": len(members) >= min_size and len(members) / max(expected, 0.1) >= 3})
    return {"window_start": str(start), "window_end": str(now), "incidents_in_window": int(len(recent)),
            "clusters": sorted(clusters, key=lambda c: -c["spike_ratio"])}
