"""Operational data store (SQLite): users, tickets + activity, knowledge-base candidates, audit log.

Kept separate from the feedback store so the two can scale / migrate independently (Postgres in production).
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.events.bus import publish
from app.workspace.auth import hash_password, verify_password

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, full_name TEXT, role TEXT NOT NULL,
  team TEXT, tier TEXT, password_hash TEXT NOT NULL, active INTEGER DEFAULT 1, created_at TEXT, last_login TEXT);
CREATE TABLE IF NOT EXISTS tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT UNIQUE, title TEXT, description TEXT, status TEXT,
  priority TEXT, category TEXT, assignment_group TEXT, support_tier TEXT, environment TEXT,
  sla_target_hrs REAL, sla_due_at TEXT, sla_breach_risk REAL, eta_p50 REAL, eta_p90 REAL,
  created_by TEXT, assignee TEXT, created_at TEXT, updated_at TEXT, resolved_at TEXT,
  suggested_resolution TEXT, similar_incidents TEXT, handoff TEXT, resolution_notes TEXT, root_cause TEXT,
  fix_worked TEXT, duplicate_of TEXT);
CREATE TABLE IF NOT EXISTS ticket_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER, ts TEXT, actor TEXT, kind TEXT, message TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS kb_candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, source TEXT, ticket_id INTEGER, submitted_by TEXT, status TEXT,
  reviewed_by TEXT, reviewed_at TEXT, review_note TEXT, payload TEXT, published_incident_id TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, role TEXT, action TEXT, target TEXT, detail TEXT);
"""
# indexes for the hot queries: queues by tier/status, "assigned to me", SLA scans, ticket timelines, review queue, audit
INDEXES = """
CREATE INDEX IF NOT EXISTS ix_tickets_queue ON tickets(support_tier, status);
CREATE INDEX IF NOT EXISTS ix_tickets_assignee ON tickets(assignee, status);
CREATE INDEX IF NOT EXISTS ix_tickets_sla ON tickets(status, sla_due_at);
CREATE INDEX IF NOT EXISTS ix_events_ticket ON ticket_events(ticket_id, ts);
CREATE INDEX IF NOT EXISTS ix_candidates_status ON kb_candidates(status, ts);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit(ts);
CREATE INDEX IF NOT EXISTS ix_audit_actor ON audit(actor, action);
"""
TICKET_STATUSES = ("open", "in_progress", "escalated", "resolved", "closed")
EVENT_FIELDS = ("id", "number", "status", "priority", "category", "assignment_group", "support_tier", "environment", "sla_target_hrs",
                "sla_due_at", "sla_breach_risk", "eta_p50", "eta_p90", "created_by", "assignee", "created_at", "updated_at",
                "resolved_at", "duplicate_of", "fix_worked")


def ticket_event_data(t: dict) -> dict:
    """The ticket snapshot carried by every ticket.* event (no free text beyond the already-masked title)."""
    return {**{k: t.get(k) for k in EVENT_FIELDS}, "title": (t.get("title") or "")[:200]}
JSON_COLS = ("suggested_resolution", "similar_incidents", "handoff")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WorkspaceStore:
    def __init__(self, path: Path):
        self.path = str(path)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(users)")}
            if "tier" not in cols:  # migration for databases created before support tiers existed
                c.execute("ALTER TABLE users ADD COLUMN tier TEXT")
            c.executescript(INDEXES)
            c.execute("PRAGMA journal_mode=WAL")  # readers never block the writer (API + background re-index)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------ users
    def ensure_user(self, username: str, password: str, role: str, full_name: str, team: str, tier: str | None = None) -> None:
        """Seed a user only if it doesn't exist (never overwrites a changed password); backfills a missing tier."""
        with self._lock, self._conn() as c:
            if not c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                c.execute("INSERT INTO users (username, full_name, role, team, tier, password_hash, created_at) VALUES (?,?,?,?,?,?,?)",
                          (username, full_name, role, team, tier, hash_password(password), now_iso()))
            elif tier:
                c.execute("UPDATE users SET tier=COALESCE(tier, ?) WHERE username=?", (tier, username))

    def create_user(self, username: str, password: str, role: str, full_name: str, team: str, tier: str | None = None) -> dict:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO users (username, full_name, role, team, tier, password_hash, created_at) VALUES (?,?,?,?,?,?,?)",
                      (username, full_name, role, team, tier, hash_password(password), now_iso()))
        return self.get_user(username)

    def least_loaded_engineer(self, tier: str) -> str | None:
        """Assignment for escalations: the active engineer of `tier` with the fewest open tickets."""
        with self._conn() as c:
            r = c.execute("SELECT u.username, (SELECT COUNT(*) FROM tickets t WHERE t.assignee=u.username "
                          "AND t.status IN ('open','in_progress','escalated')) n FROM users u "
                          "WHERE u.active=1 AND u.role='engineer' AND u.tier=? ORDER BY n, u.username LIMIT 1", (tier,)).fetchone()
        return r["username"] if r else None

    def authenticate(self, username: str, password: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
        if not r or not verify_password(password, r["password_hash"]):
            return None
        with self._lock, self._conn() as c:
            c.execute("UPDATE users SET last_login=? WHERE id=?", (now_iso(), r["id"]))
        return self.get_user(username)

    def get_user(self, username: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT id, username, full_name, role, team, tier, active, created_at, last_login FROM users WHERE username=?",
                          (username,)).fetchone()
        return dict(r) if r else None

    def list_users(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT id, username, full_name, role, team, tier, active, created_at, last_login "
                                               "FROM users ORDER BY role, tier, username")]

    def update_user(self, username: str, role: str | None = None, active: bool | None = None, password: str | None = None,
                    tier: str | None = None) -> dict | None:
        sets, vals = [], []
        if tier:
            sets.append("tier=?"); vals.append(tier)  # noqa: E702
        if role:
            sets.append("role=?"); vals.append(role)  # noqa: E702
        if active is not None:
            sets.append("active=?"); vals.append(int(active))  # noqa: E702
        if password:
            sets.append("password_hash=?"); vals.append(hash_password(password))  # noqa: E702
        if sets:
            with self._lock, self._conn() as c:
                c.execute(f"UPDATE users SET {', '.join(sets)} WHERE username=?", (*vals, username))
        return self.get_user(username)

    # ------------------------------------------------------------------ audit
    def audit(self, actor: str, role: str, action: str, target: str = "", detail: dict | None = None) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO audit (ts, actor, role, action, target, detail) VALUES (?,?,?,?,?,?)",
                      (now_iso(), actor, role, action, target, json.dumps(detail or {}, default=str)))
        data = {"actor": actor, "role": role, "action": action, "target": target, "detail": detail or {}}
        publish(f"audit.{action}", data, key=target or actor)
        if action.startswith("kb_"):  # knowledge-base lifecycle also gets its own topic
            publish(f"kb.{action[3:]}", data, key=target)

    def audit_log(self, limit: int = 200, actor: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM audit", []
        if actor:
            q += " WHERE actor=?"; args.append(actor)  # noqa: E702
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
        return [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]

    # ------------------------------------------------------------------ tickets
    def create_ticket(self, actor: str, **t) -> dict:
        created = datetime.now(timezone.utc)
        due = created + timedelta(hours=float(t.get("sla_target_hrs") or 24))
        cols = ["title", "description", "priority", "category", "assignment_group", "support_tier", "environment",
                "sla_target_hrs", "sla_breach_risk", "eta_p50", "eta_p90", "suggested_resolution", "similar_incidents", "duplicate_of"]
        vals = [json.dumps(t.get(k)) if k in JSON_COLS else t.get(k) for k in cols]
        with self._lock, self._conn() as c:
            cur = c.execute(f"INSERT INTO tickets ({', '.join(cols)}, status, created_by, assignee, created_at, updated_at, sla_due_at) "
                            f"VALUES ({', '.join('?' * len(cols))}, 'open', ?, ?, ?, ?, ?)",
                            (*vals, actor, actor, created.isoformat(timespec="seconds"), created.isoformat(timespec="seconds"),
                             due.isoformat(timespec="seconds")))
            tid = cur.lastrowid
            c.execute("UPDATE tickets SET number=? WHERE id=?", (f"TCK-{tid:05d}", tid))
        self.add_event(tid, actor, "created", f"Ticket created ({t.get('priority')}, {t.get('category')})")
        ticket = self.get_ticket(tid)
        publish("ticket.created", ticket_event_data(ticket), key=ticket["number"])
        return ticket

    def get_ticket(self, tid: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
            if not r:
                return None
            ev = [dict(e) for e in c.execute("SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id", (tid,))]
        d = self._ticket_row(r)
        d["events"] = [{**e, "data": json.loads(e["data"] or "{}")} for e in ev]
        return d

    @staticmethod
    def _ticket_row(r) -> dict:
        d = dict(r)
        for k in JSON_COLS:
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def list_tickets(self, assignee: str | None = None, status: list[str] | None = None, limit: int = 200,
                     tier: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM tickets WHERE 1=1", []
        if assignee:
            q += " AND assignee=?"; args.append(assignee)  # noqa: E702
        if tier:
            q += " AND support_tier=?"; args.append(tier)  # noqa: E702
        if status:
            q += f" AND status IN ({', '.join('?' * len(status))})"; args += status  # noqa: E702
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY CASE status WHEN 'resolved' THEN 1 WHEN 'closed' THEN 2 ELSE 0 END, priority, sla_due_at LIMIT ?",
                             (*args, limit)).fetchall()
        return [self._ticket_row(r) for r in rows]

    def update_ticket(self, tid: int, actor: str, event: str, message: str, data: dict | None = None, **fields) -> dict | None:
        fields["updated_at"] = now_iso()
        for k in JSON_COLS:
            if k in fields:
                fields[k] = json.dumps(fields[k])
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE tickets SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), tid))
        self.add_event(tid, actor, event, message, data)
        ticket = self.get_ticket(tid)
        if ticket:
            publish(f"ticket.{event}", {**ticket_event_data(ticket), "actor": actor, "message": message[:500]}, key=ticket["number"])
        return ticket

    def add_event(self, tid: int, actor: str, kind: str, message: str, data: dict | None = None) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO ticket_events (ticket_id, ts, actor, kind, message, data) VALUES (?,?,?,?,?,?)",
                      (tid, now_iso(), actor, kind, message, json.dumps(data or {}, default=str)))

    def ticket_stats(self) -> dict:
        now = now_iso()
        with self._conn() as c:
            by_status = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM tickets GROUP BY status")}
            open_n = c.execute("SELECT COUNT(*) FROM tickets WHERE status IN ('open','in_progress','escalated')").fetchone()[0]
            breached = c.execute("SELECT COUNT(*) FROM tickets WHERE status IN ('open','in_progress','escalated') AND sla_due_at < ?",
                                 (now,)).fetchone()[0]
            resolved = c.execute("SELECT COUNT(*), AVG((julianday(resolved_at)-julianday(created_at))*24) FROM tickets "
                                 "WHERE resolved_at IS NOT NULL").fetchone()
            kb_fixed = c.execute("SELECT COUNT(*) FROM tickets WHERE fix_worked='yes'").fetchone()[0]
        return {"by_status": by_status, "open": open_n, "sla_breached_open": breached, "resolved": resolved[0],
                "mttr_hours": round(resolved[1], 2) if resolved[1] else None, "resolved_with_kb_fix": kb_fixed}

    # ------------------------------------------------------------------ knowledge-base candidates
    def add_candidate(self, source: str, submitted_by: str, payload: dict, ticket_id: int | None = None) -> int:
        with self._lock, self._conn() as c:
            return int(c.execute("INSERT INTO kb_candidates (ts, source, ticket_id, submitted_by, status, payload) VALUES (?,?,?,?,?,?)",
                                 (now_iso(), source, ticket_id, submitted_by, "pending", json.dumps(payload, default=str))).lastrowid)

    def candidates(self, status: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM kb_candidates", []
        if status:
            q += " WHERE status=?"; args.append(status)  # noqa: E702
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY id DESC", args).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]

    def get_candidate(self, cid: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM kb_candidates WHERE id=?", (cid,)).fetchone()
        return {**dict(r), "payload": json.loads(r["payload"])} if r else None

    def review_candidate(self, cid: int, reviewer: str, status: str, note: str | None, payload: dict | None = None,
                         published_incident_id: str | None = None) -> dict | None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE kb_candidates SET status=?, reviewed_by=?, reviewed_at=?, review_note=?, "
                      "payload=COALESCE(?, payload), published_incident_id=? WHERE id=?",
                      (status, reviewer, now_iso(), note, json.dumps(payload) if payload else None, published_incident_id, cid))
        return self.get_candidate(cid)
