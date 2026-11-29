"""Query log, user feedback and drafted KB articles - repository over the SQLAlchemy ORM (app/db/models.py)."""
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import sessionmaker

from app.db.base import make_engine
from app.db.models import FEEDBACK_TABLES, Feedback, KBDraft, QueryLog, row_dict
from app.db.schema import ensure_schema
from app.events.bus import publish

FIX_SCORE = {"yes": 1.0, "partly": 0.3, "no": -1.0}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FeedbackStore:
    def __init__(self, target: str | Path):
        """`target` = a SQLAlchemy URL (DATABASE_URL) or a SQLite file path."""
        self.engine = make_engine(target)
        ensure_schema(self.engine, FEEDBACK_TABLES)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self._boost_cache: tuple[float, dict] = (0.0, {})

    def log_query(self, endpoint: str, query: str, filters: dict, top_ids: list[str], confidence: float, in_scope: bool,
                  model_used: str | None = None, fallback_level: int | None = None, mode: str | None = None,
                  prompt_version: str | None = None, latency_ms: float | None = None, trace_id: str | None = None) -> int:
        with self.Session.begin() as s:
            row = QueryLog(ts=_now(), endpoint=endpoint, query=query, filters=filters, top_ids=top_ids, confidence=confidence,
                           in_scope=int(in_scope), model_used=model_used, fallback_level=fallback_level, mode=mode,
                           prompt_version=prompt_version, latency_ms=latency_ms, trace_id=trace_id)
            s.add(row)
            s.flush()
            qid = row.id
        publish(f"query.{endpoint}", {"query_log_id": qid, "query": query[:500], "filters": filters, "top_ids": top_ids[:5],
                                      "confidence": confidence, "in_scope": bool(in_scope), "model_used": model_used,
                                      "fallback_level": fallback_level, "mode": mode, "prompt_version": prompt_version,
                                      "latency_ms": latency_ms, "trace_id": trace_id}, key=str(qid))
        return qid

    def add_feedback(self, **fb) -> int:
        keys = ("query_log_id", "query", "incident_id", "rating", "fix_worked", "correct_incident_id", "comment")
        with self.Session.begin() as s:
            row = Feedback(ts=_now(), **{k: fb.get(k) for k in keys})
            s.add(row)
            s.flush()
            fid = row.id
        self._boost_cache = (0.0, {})
        publish("feedback.given", {"feedback_id": fid, **{k: fb.get(k) for k in (
            "query_log_id", "incident_id", "rating", "fix_worked", "correct_incident_id")}}, key=fb.get("incident_id"))
        return fid

    def trace_id_for(self, query_log_id: int | None) -> str | None:
        """LangSmith run id of the answer a feedback refers to (so human feedback lands on the right trace)."""
        if not query_log_id:
            return None
        with self.Session() as s:
            return s.scalar(select(QueryLog.trace_id).where(QueryLog.id == query_log_id))

    def incident_boosts(self, ttl_s: float = 30) -> dict[str, float]:
        """Bayesian-smoothed vote per incident in [-1, 1]: 2*(up+1)/(up+down+2) - 1."""
        ts, cached = self._boost_cache
        if time.monotonic() - ts < ttl_s:
            return cached
        votes: dict[str, list[int]] = {}
        with self.Session() as s:
            rows = s.execute(select(Feedback.incident_id, Feedback.rating, Feedback.fix_worked, Feedback.correct_incident_id)).all()
        for iid, rating, worked, correct in rows:
            if iid:
                v = votes.setdefault(iid, [0, 0])
                if rating == "up" or worked == "yes":
                    v[0] += 1
                if rating == "down" or worked == "no":
                    v[1] += 1
            if correct:
                votes.setdefault(correct, [0, 0])[0] += 2
        boosts = {k: 2 * (u + 1) / (u + d + 2) - 1 for k, (u, d) in votes.items()}
        self._boost_cache = (time.monotonic(), boosts)
        return boosts

    def fix_outcomes(self, incident_to_rc: dict[str, str]) -> dict[str, float]:
        """Average 'did the fix work' outcome per root cause, in [-1, 1]."""
        agg: dict[str, list[float]] = {}
        with self.Session() as s:
            rows = s.execute(select(Feedback.incident_id, Feedback.fix_worked).where(Feedback.fix_worked.is_not(None))).all()
        for iid, worked in rows:
            rc = incident_to_rc.get(iid)
            if rc and worked in FIX_SCORE:
                agg.setdefault(rc, []).append(FIX_SCORE[worked])
        return {k: sum(v) / len(v) for k, v in agg.items()}

    def stats(self) -> dict:
        def n_if(cond):
            return func.sum(case((cond, 1), else_=0))

        with self.Session() as s:
            q = s.execute(select(func.count(QueryLog.id).label("n"), func.avg(QueryLog.confidence).label("conf"),
                                 func.avg(QueryLog.in_scope).label("scope"), func.avg(QueryLog.latency_ms).label("lat"),
                                 n_if(QueryLog.mode == "extractive").label("extractive"))).one()
            f = s.execute(select(func.count(Feedback.id).label("n"), n_if(Feedback.rating == "up").label("up"),
                                 n_if(Feedback.rating == "down").label("down"), n_if(Feedback.fix_worked == "yes").label("fy"),
                                 n_if(Feedback.fix_worked == "partly").label("fp"), n_if(Feedback.fix_worked == "no").label("fn"))).one()
            models = s.execute(select(QueryLog.model_used, QueryLog.fallback_level, func.count().label("n"))
                               .where(QueryLog.endpoint == "resolve").group_by(QueryLog.model_used, QueryLog.fallback_level)
                               .order_by(func.count().desc())).all()
        return {"queries": dict(q._mapping), "feedback": dict(f._mapping), "llm_usage": [dict(r._mapping) for r in models]}

    def recent_feedback(self, limit: int = 50) -> list[dict]:
        with self.Session() as s:
            return [row_dict(r) for r in s.scalars(select(Feedback).order_by(Feedback.id.desc()).limit(limit))]

    def knowledge_gaps(self, conf_threshold: float = 0.5, limit: int = 30) -> list[dict]:
        """Queries the KB answered badly: out of scope, low confidence, or thumbs-down."""
        key = func.lower(func.trim(QueryLog.query))
        negative = func.sum(case((or_(Feedback.rating == "down", Feedback.fix_worked == "no"), 1), else_=0))
        q = (select(func.min(QueryLog.query).label("query"), func.min(QueryLog.confidence).label("conf"),
                    func.count().label("n"), func.max(QueryLog.ts).label("last_seen"), negative.label("negative"))
             .join(Feedback, Feedback.query_log_id == QueryLog.id, isouter=True)
             .where(QueryLog.endpoint.in_(("resolve", "search"))).group_by(key)
             .having(or_(func.min(QueryLog.confidence) < conf_threshold, negative > 0))
             .order_by(func.count().desc(), func.min(QueryLog.confidence)).limit(limit))
        with self.Session() as s:
            return [dict(r._mapping) for r in s.execute(q)]

    def save_draft(self, query: str, draft: dict) -> int:
        with self.Session.begin() as s:
            row = KBDraft(ts=_now(), query=query, draft=draft, status="pending_review")
            s.add(row)
            s.flush()
            return row.id

    def drafts(self) -> list[dict]:
        with self.Session() as s:
            return [row_dict(r) for r in s.scalars(select(KBDraft).order_by(KBDraft.id.desc()))]
