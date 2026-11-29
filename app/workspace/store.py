"""Operational data store: users, tickets + activity, knowledge-base candidates, audit log.

Repository over the SQLAlchemy ORM models in app/db/models.py. Runs on SQLite by default and on Postgres / Oracle
by changing DATABASE_URL; every method keeps the dict-shaped results the API and services use.
"""
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import sessionmaker

from app.db.base import make_engine
from app.db.models import WORKSPACE_TABLES, AuditLog, KBCandidate, Ticket, TicketEvent, User, row_dict
from app.db.schema import ensure_schema
from app.events.bus import publish
from app.workspace.auth import hash_password, verify_password

TICKET_STATUSES = ("open", "in_progress", "escalated", "resolved", "closed")
ACTIVE = ("open", "in_progress", "escalated")
EVENT_FIELDS = ("id", "number", "status", "priority", "category", "assignment_group", "support_tier", "environment", "sla_target_hrs",
                "sla_due_at", "sla_breach_risk", "eta_p50", "eta_p90", "created_by", "assignee", "created_at", "updated_at",
                "resolved_at", "duplicate_of", "fix_worked")
USER_FIELDS = ("id", "username", "full_name", "role", "team", "tier", "active", "created_at", "last_login")
JSON_COLS = ("suggested_resolution", "similar_incidents", "handoff")


def ticket_event_data(t: dict) -> dict:
    """The ticket snapshot carried by every ticket.* event (no free text beyond the already-masked title)."""
    return {**{k: t.get(k) for k in EVENT_FIELDS}, "title": (t.get("title") or "")[:200]}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _user(u: User | None) -> dict | None:
    return {k: getattr(u, k) for k in USER_FIELDS} if u else None


class WorkspaceStore:
    def __init__(self, target: str | Path):
        """`target` = a SQLAlchemy URL (DATABASE_URL) or a SQLite file path."""
        self.engine = make_engine(target)
        ensure_schema(self.engine, WORKSPACE_TABLES)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self._lock = threading.Lock()  # serialises writers on SQLite; harmless on server databases

    # ------------------------------------------------------------------ users
    def ensure_user(self, username: str, password: str, role: str, full_name: str, team: str, tier: str | None = None) -> None:
        """Seed a user only if it doesn't exist (never overwrites a changed password); backfills a missing tier."""
        with self._lock, self.Session.begin() as s:
            u = s.scalar(select(User).where(User.username == username))
            if u is None:
                s.add(User(username=username, full_name=full_name, role=role, team=team, tier=tier,
                           password_hash=hash_password(password), created_at=now_iso()))
            elif tier and not u.tier:
                u.tier = tier

    def create_user(self, username: str, password: str, role: str, full_name: str, team: str, tier: str | None = None) -> dict:
        with self._lock, self.Session.begin() as s:
            s.add(User(username=username, full_name=full_name, role=role, team=team, tier=tier,
                       password_hash=hash_password(password), created_at=now_iso()))
        return self.get_user(username)

    def least_loaded_engineer(self, tier: str) -> str | None:
        """Assignment for escalations: the active engineer of `tier` with the fewest open tickets."""
        open_count = (select(func.count(Ticket.id)).where(Ticket.assignee == User.username, Ticket.status.in_(ACTIVE))
                      .correlate(User).scalar_subquery())
        q = (select(User.username).where(User.active == 1, User.role == "engineer", User.tier == tier)
             .order_by(open_count, User.username).limit(1))
        with self.Session() as s:
            return s.scalar(q)

    def authenticate(self, username: str, password: str) -> dict | None:
        with self._lock, self.Session.begin() as s:
            u = s.scalar(select(User).where(User.username == username, User.active == 1))
            if not u or not verify_password(password, u.password_hash):
                return None
            u.last_login = now_iso()
            return _user(u)

    def get_user(self, username: str) -> dict | None:
        with self.Session() as s:
            return _user(s.scalar(select(User).where(User.username == username)))

    def list_users(self) -> list[dict]:
        with self.Session() as s:
            return [_user(u) for u in s.scalars(select(User).order_by(User.role, User.tier, User.username))]

    def update_user(self, username: str, role: str | None = None, active: bool | None = None, password: str | None = None,
                    tier: str | None = None) -> dict | None:
        with self._lock, self.Session.begin() as s:
            u = s.scalar(select(User).where(User.username == username))
            if u:
                if tier:
                    u.tier = tier
                if role:
                    u.role = role
                if active is not None:
                    u.active = int(active)
                if password:
                    u.password_hash = hash_password(password)
        return self.get_user(username)

    # ------------------------------------------------------------------ audit
    def audit(self, actor: str, role: str, action: str, target: str = "", detail: dict | None = None) -> None:
        with self._lock, self.Session.begin() as s:
            s.add(AuditLog(ts=now_iso(), actor=actor, role=role, action=action, target=target, detail=detail or {}))
        data = {"actor": actor, "role": role, "action": action, "target": target, "detail": detail or {}}
        publish(f"audit.{action}", data, key=target or actor)
        if action.startswith("kb_"):  # knowledge-base lifecycle also gets its own topic
            publish(f"kb.{action[3:]}", data, key=target)

    def audit_log(self, limit: int = 200, actor: str | None = None) -> list[dict]:
        q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
        if actor:
            q = q.where(AuditLog.actor == actor)
        with self.Session() as s:
            return [{**row_dict(a), "detail": a.detail or {}} for a in s.scalars(q)]

    # ------------------------------------------------------------------ tickets
    def create_ticket(self, actor: str, **t) -> dict:
        created = datetime.now(timezone.utc)
        due = created + timedelta(hours=float(t.get("sla_target_hrs") or 24))
        fields = ("title", "description", "priority", "category", "assignment_group", "support_tier", "environment",
                  "sla_target_hrs", "sla_breach_risk", "eta_p50", "eta_p90", "suggested_resolution", "similar_incidents", "duplicate_of")
        with self._lock, self.Session.begin() as s:
            ticket = Ticket(**{k: t.get(k) for k in fields}, status="open", created_by=actor, assignee=actor,
                            created_at=created.isoformat(timespec="seconds"), updated_at=created.isoformat(timespec="seconds"),
                            sla_due_at=due.isoformat(timespec="seconds"))
            s.add(ticket)
            s.flush()                                   # assigns the primary key
            ticket.number = f"TCK-{ticket.id:05d}"
            tid = ticket.id
        self.add_event(tid, actor, "created", f"Ticket created ({t.get('priority')}, {t.get('category')})")
        out = self.get_ticket(tid)
        publish("ticket.created", ticket_event_data(out), key=out["number"])
        return out

    @staticmethod
    def _ticket_dict(t: Ticket, events: bool = False) -> dict:
        d = row_dict(t)
        if events:
            d["events"] = [{**row_dict(e), "data": e.data or {}} for e in t.events]
        return d

    def get_ticket(self, tid: int) -> dict | None:
        with self.Session() as s:
            t = s.get(Ticket, tid)
            return self._ticket_dict(t, events=True) if t else None

    def list_tickets(self, assignee: str | None = None, status: list[str] | None = None, limit: int = 200,
                     tier: str | None = None) -> list[dict]:
        q = select(Ticket)
        if assignee:
            q = q.where(Ticket.assignee == assignee)
        if tier:
            q = q.where(Ticket.support_tier == tier)
        if status:
            q = q.where(Ticket.status.in_(status))
        done_last = case((Ticket.status == "resolved", 1), (Ticket.status == "closed", 2), else_=0)
        q = q.order_by(done_last, Ticket.priority, Ticket.sla_due_at).limit(limit)
        with self.Session() as s:
            return [self._ticket_dict(t) for t in s.scalars(q)]

    def update_ticket(self, tid: int, actor: str, event: str, message: str, data: dict | None = None, **fields) -> dict | None:
        fields["updated_at"] = now_iso()
        with self._lock, self.Session.begin() as s:
            s.execute(update(Ticket).where(Ticket.id == tid).values(**fields))
        self.add_event(tid, actor, event, message, data)
        ticket = self.get_ticket(tid)
        if ticket:
            publish(f"ticket.{event}", {**ticket_event_data(ticket), "actor": actor, "message": message[:500]}, key=ticket["number"])
        return ticket

    def add_event(self, tid: int, actor: str, kind: str, message: str, data: dict | None = None) -> None:
        with self._lock, self.Session.begin() as s:
            s.add(TicketEvent(ticket_id=tid, ts=now_iso(), actor=actor, kind=kind, message=message, data=data or {}))

    def ticket_stats(self) -> dict:
        now = now_iso()
        with self.Session() as s:
            by_status = dict(s.execute(select(Ticket.status, func.count()).group_by(Ticket.status)).all())
            open_n = s.scalar(select(func.count()).where(Ticket.status.in_(ACTIVE)))
            breached = s.scalar(select(func.count()).where(Ticket.status.in_(ACTIVE), Ticket.sla_due_at < now))
            done = s.execute(select(Ticket.created_at, Ticket.resolved_at).where(Ticket.resolved_at.is_not(None))).all()
            kb_fixed = s.scalar(select(func.count()).where(Ticket.fix_worked == "yes"))
        hours = [(datetime.fromisoformat(r) - datetime.fromisoformat(c)).total_seconds() / 3600 for c, r in done if c and r]
        return {"by_status": by_status, "open": open_n, "sla_breached_open": breached, "resolved": len(done),
                "mttr_hours": round(sum(hours) / len(hours), 2) if hours else None, "resolved_with_kb_fix": kb_fixed}

    # ------------------------------------------------------------------ knowledge-base candidates
    def add_candidate(self, source: str, submitted_by: str, payload: dict, ticket_id: int | None = None) -> int:
        with self._lock, self.Session.begin() as s:
            c = KBCandidate(ts=now_iso(), source=source, ticket_id=ticket_id, submitted_by=submitted_by, status="pending", payload=payload)
            s.add(c)
            s.flush()
            return c.id

    def candidates(self, status: str | None = None) -> list[dict]:
        q = select(KBCandidate).order_by(KBCandidate.id.desc())
        if status:
            q = q.where(KBCandidate.status == status)
        with self.Session() as s:
            return [{**row_dict(c), "payload": c.payload or {}} for c in s.scalars(q)]

    def get_candidate(self, cid: int) -> dict | None:
        with self.Session() as s:
            c = s.get(KBCandidate, cid)
            return {**row_dict(c), "payload": c.payload or {}} if c else None

    def review_candidate(self, cid: int, reviewer: str, status: str, note: str | None, payload: dict | None = None,
                         published_incident_id: str | None = None) -> dict | None:
        with self._lock, self.Session.begin() as s:
            c = s.get(KBCandidate, cid)
            if c:
                c.status, c.reviewed_by, c.reviewed_at, c.review_note = status, reviewer, now_iso(), note
                if payload:
                    c.payload = payload
                c.published_incident_id = published_incident_id
        return self.get_candidate(cid)
