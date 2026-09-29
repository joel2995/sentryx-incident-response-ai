"""Persistence for Rex conversations (SQLAlchemy ORM). A conversation can be linked to a ticket, so it travels with the
ticket from L1 to L2 to L3 - every tier sees the same story (facts, steps tried, remaining causes)."""
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.base import make_engine
from app.db.models import WORKSPACE_TABLES, RexConversation, RexMessage, row_dict
from app.db.schema import ensure_schema


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RexStore:
    def __init__(self, target: str | Path):
        self.engine = make_engine(target)
        ensure_schema(self.engine, WORKSPACE_TABLES)  # conversations reference tickets
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    @staticmethod
    def _dict(c: RexConversation, messages: bool = True) -> dict:
        d = {**row_dict(c), "state": c.state or {}}
        if messages:
            d["messages"] = [row_dict(m) | {"meta": m.meta or {}} for m in c.messages]
        return d

    def create(self, owner: str, title: str, state: dict, ticket_id: int | None = None) -> dict:
        with self.Session.begin() as s:
            c = RexConversation(owner=owner, title=title[:200], state=state, ticket_id=ticket_id, status=state.get("status", "diagnosing"),
                                created_at=_now(), updated_at=_now())
            s.add(c)
            s.flush()
            cid = c.id
        return self.get(cid)

    def get(self, cid: int) -> dict | None:
        with self.Session() as s:
            c = s.get(RexConversation, cid)
            return self._dict(c) if c else None

    def by_ticket(self, ticket_id: int) -> dict | None:
        with self.Session() as s:
            c = s.scalar(select(RexConversation).where(RexConversation.ticket_id == ticket_id))
            return self._dict(c) if c else None

    def save(self, cid: int, state: dict, status: str | None = None, ticket_id: int | None = None, title: str | None = None) -> None:
        with self.Session.begin() as s:
            c = s.get(RexConversation, cid)
            c.state, c.updated_at = state, _now()
            if status:
                c.status = status
            if ticket_id:
                c.ticket_id = ticket_id
            if title:
                c.title = title[:200]

    def add_message(self, cid: int, sender: str, text: str, author: str | None = None, role: str | None = None,
                    tier: str | None = None, meta: dict | None = None) -> None:
        with self.Session.begin() as s:
            s.add(RexMessage(conversation_id=cid, ts=_now(), sender=sender, text=text, author=author, role=role, tier=tier, meta=meta or {}))

    def recent(self, owner: str, limit: int = 10) -> list[dict]:
        q = select(RexConversation).where(RexConversation.owner == owner).order_by(RexConversation.updated_at.desc()).limit(limit)
        with self.Session() as s:
            return [self._dict(c, messages=False) for c in s.scalars(q)]

    def unresolved(self, limit: int = 30) -> list[dict]:
        """Knowledge gaps: conversations that ended escalated or stuck (no documented fix worked)."""
        q = (select(RexConversation).where(RexConversation.status.in_(("escalated", "stuck")))
             .order_by(RexConversation.updated_at.desc()).limit(limit))
        with self.Session() as s:
            return [self._dict(c, messages=False) for c in s.scalars(q)]
