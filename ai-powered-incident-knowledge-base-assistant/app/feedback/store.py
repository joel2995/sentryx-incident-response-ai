"""SQLite store for query logs, user feedback and drafted KB articles (swap for Postgres in production)."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.events.bus import publish

SCHEMA = """
CREATE TABLE IF NOT EXISTS query_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, endpoint TEXT, query TEXT, filters TEXT, top_ids TEXT,
  confidence REAL, in_scope INTEGER, model_used TEXT, fallback_level INTEGER, mode TEXT, prompt_version TEXT,
  latency_ms REAL);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, query_log_id INTEGER, query TEXT, incident_id TEXT,
  rating TEXT, fix_worked TEXT, correct_incident_id TEXT, comment TEXT);
CREATE TABLE IF NOT EXISTS kb_drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, query TEXT, draft TEXT, status TEXT DEFAULT 'pending_review');
CREATE INDEX IF NOT EXISTS ix_query_log_ts ON query_log(ts);
CREATE INDEX IF NOT EXISTS ix_feedback_incident ON feedback(incident_id);
CREATE INDEX IF NOT EXISTS ix_feedback_query_log ON feedback(query_log_id);
"""
FIX_SCORE = {"yes": 1.0, "partly": 0.3, "no": -1.0}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FeedbackStore:
    def __init__(self, path: Path):
        self.path = str(path)
        self._lock = threading.Lock()
        self._boost_cache: tuple[float, dict] = (0.0, {})
        with self._conn() as c:
            c.executescript(SCHEMA)
            if "trace_id" not in {r["name"] for r in c.execute("PRAGMA table_info(query_log)")}:
                c.execute("ALTER TABLE query_log ADD COLUMN trace_id TEXT")  # migration: LangSmith run id
            c.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def log_query(self, endpoint: str, query: str, filters: dict, top_ids: list[str], confidence: float, in_scope: bool,
                  model_used: str | None = None, fallback_level: int | None = None, mode: str | None = None,
                  prompt_version: str | None = None, latency_ms: float | None = None, trace_id: str | None = None) -> int:
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO query_log (ts,endpoint,query,filters,top_ids,confidence,in_scope,model_used,"
                            "fallback_level,mode,prompt_version,latency_ms,trace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (_now(), endpoint, query, json.dumps(filters, default=str), json.dumps(top_ids), confidence,
                             int(in_scope), model_used, fallback_level, mode, prompt_version, latency_ms, trace_id))
            qid = int(cur.lastrowid)
        publish(f"query.{endpoint}", {"query_log_id": qid, "query": query[:500], "filters": filters, "top_ids": top_ids[:5],
                                      "confidence": confidence, "in_scope": bool(in_scope), "model_used": model_used,
                                      "fallback_level": fallback_level, "mode": mode, "prompt_version": prompt_version,
                                      "latency_ms": latency_ms, "trace_id": trace_id}, key=str(qid))
        return qid

    def add_feedback(self, **fb) -> int:
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO feedback (ts,query_log_id,query,incident_id,rating,fix_worked,correct_incident_id,comment)"
                            " VALUES (?,?,?,?,?,?,?,?)",
                            (_now(), fb.get("query_log_id"), fb.get("query"), fb.get("incident_id"), fb.get("rating"),
                             fb.get("fix_worked"), fb.get("correct_incident_id"), fb.get("comment")))
        self._boost_cache = (0.0, {})
        fid = int(cur.lastrowid)
        publish("feedback.given", {"feedback_id": fid, **{k: fb.get(k) for k in (
            "query_log_id", "incident_id", "rating", "fix_worked", "correct_incident_id")}}, key=fb.get("incident_id"))
        return fid

    def trace_id_for(self, query_log_id: int | None) -> str | None:
        """LangSmith run id of the answer a feedback refers to (so human feedback lands on the right trace)."""
        if not query_log_id:
            return None
        with self._conn() as c:
            r = c.execute("SELECT trace_id FROM query_log WHERE id=?", (query_log_id,)).fetchone()
        return r["trace_id"] if r else None

    def incident_boosts(self, ttl_s: float = 30) -> dict[str, float]:
        """Bayesian-smoothed vote per incident in [-1, 1]: 2*(up+1)/(up+down+2) - 1."""
        ts, cached = self._boost_cache
        if time.monotonic() - ts < ttl_s:
            return cached
        votes: dict[str, list[int]] = {}
        with self._conn() as c:
            for r in c.execute("SELECT incident_id, rating, fix_worked, correct_incident_id FROM feedback"):
                if r["incident_id"]:
                    v = votes.setdefault(r["incident_id"], [0, 0])
                    if r["rating"] == "up" or r["fix_worked"] == "yes":
                        v[0] += 1
                    if r["rating"] == "down" or r["fix_worked"] == "no":
                        v[1] += 1
                if r["correct_incident_id"]:
                    votes.setdefault(r["correct_incident_id"], [0, 0])[0] += 2
        boosts = {k: 2 * (u + 1) / (u + d + 2) - 1 for k, (u, d) in votes.items()}
        self._boost_cache = (time.monotonic(), boosts)
        return boosts

    def fix_outcomes(self, incident_to_rc: dict[str, str]) -> dict[str, float]:
        """Average 'did the fix work' outcome per root cause, in [-1, 1]."""
        agg: dict[str, list[float]] = {}
        with self._conn() as c:
            for r in c.execute("SELECT incident_id, fix_worked FROM feedback WHERE fix_worked IS NOT NULL"):
                rc = incident_to_rc.get(r["incident_id"])
                if rc:
                    agg.setdefault(rc, []).append(FIX_SCORE[r["fix_worked"]])
        return {k: sum(v) / len(v) for k, v in agg.items()}

    def stats(self) -> dict:
        with self._conn() as c:
            q = c.execute("SELECT COUNT(*) n, AVG(confidence) conf, AVG(in_scope) scope, AVG(latency_ms) lat, "
                          "SUM(mode='extractive') extractive FROM query_log").fetchone()
            f = c.execute("SELECT COUNT(*) n, SUM(rating='up') up, SUM(rating='down') down, SUM(fix_worked='yes') fy, "
                          "SUM(fix_worked='partly') fp, SUM(fix_worked='no') fn FROM feedback").fetchone()
            models = [dict(r) for r in c.execute("SELECT model_used, fallback_level, COUNT(*) n FROM query_log "
                                                  "WHERE endpoint='resolve' GROUP BY 1,2 ORDER BY n DESC")]
        return {"queries": dict(q), "feedback": dict(f), "llm_usage": models}

    def recent_feedback(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT ?", (limit,))]

    def knowledge_gaps(self, conf_threshold: float = 0.5, limit: int = 30) -> list[dict]:
        """Queries the KB answered badly: out of scope, low confidence, or thumbs-down."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT q.query, MIN(q.confidence) conf, COUNT(*) n, MAX(q.ts) last_seen, "
                "SUM(CASE WHEN f.rating='down' OR f.fix_worked='no' THEN 1 ELSE 0 END) negative "
                "FROM query_log q LEFT JOIN feedback f ON f.query_log_id = q.id "
                "WHERE q.endpoint IN ('resolve','search') GROUP BY lower(trim(q.query)) "
                "HAVING conf < ? OR negative > 0 ORDER BY n DESC, conf ASC LIMIT ?", (conf_threshold, limit))
            return [dict(r) for r in rows]

    def save_draft(self, query: str, draft: dict) -> int:
        with self._lock, self._conn() as c:
            return int(c.execute("INSERT INTO kb_drafts (ts,query,draft) VALUES (?,?,?)",
                                 (_now(), query, json.dumps(draft))).lastrowid)

    def drafts(self) -> list[dict]:
        with self._conn() as c:
            return [{**dict(r), "draft": json.loads(r["draft"])} for r in c.execute("SELECT * FROM kb_drafts ORDER BY id DESC")]
