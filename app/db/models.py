"""ORM models (SQLAlchemy 2.0 typed mappings). Table and column names match the original schema exactly, so existing
databases are read as-is; indexes cover the hot paths (queues, "assigned to me", SLA scans, timelines, review queue)."""
from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONText


# ---------------------------------------------------------------- workspace: people, tickets, knowledge, audit
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), nullable=False)          # engineer | admin
    team: Mapped[str | None] = mapped_column(String(120))
    tier: Mapped[str | None] = mapped_column(String(4))                    # L1 | L2 | L3 (engineers)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str | None] = mapped_column(String(32))
    last_login: Mapped[str | None] = mapped_column(String(32))


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    number: Mapped[str | None] = mapped_column(String(20), unique=True)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(20))
    priority: Mapped[str | None] = mapped_column(String(4))
    category: Mapped[str | None] = mapped_column(String(60))
    assignment_group: Mapped[str | None] = mapped_column(String(120))
    support_tier: Mapped[str | None] = mapped_column(String(4))
    environment: Mapped[str | None] = mapped_column(String(40))
    sla_target_hrs: Mapped[float | None] = mapped_column(Float)
    sla_due_at: Mapped[str | None] = mapped_column(String(32))
    sla_breach_risk: Mapped[float | None] = mapped_column(Float)
    eta_p50: Mapped[float | None] = mapped_column(Float)
    eta_p90: Mapped[float | None] = mapped_column(Float)
    created_by: Mapped[str | None] = mapped_column(String(64))
    assignee: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[str | None] = mapped_column(String(32))
    resolved_at: Mapped[str | None] = mapped_column(String(32))
    suggested_resolution: Mapped[dict | None] = mapped_column(JSONText)
    similar_incidents: Mapped[list | None] = mapped_column(JSONText)
    handoff: Mapped[dict | None] = mapped_column(JSONText)
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    root_cause: Mapped[str | None] = mapped_column(Text)
    fix_worked: Mapped[str | None] = mapped_column(String(10))
    duplicate_of: Mapped[str | None] = mapped_column(String(20))

    events: Mapped[list["TicketEvent"]] = relationship(back_populates="ticket", order_by="TicketEvent.id", lazy="selectin")

    __table_args__ = (Index("ix_tickets_queue", "support_tier", "status"), Index("ix_tickets_assignee", "assignee", "status"),
                      Index("ix_tickets_sla", "status", "sla_due_at"))


class TicketEvent(Base):
    __tablename__ = "ticket_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(Integer, ForeignKey("tickets.id"))
    ts: Mapped[str | None] = mapped_column(String(32))
    actor: Mapped[str | None] = mapped_column(String(64))
    kind: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSONText)

    ticket: Mapped[Ticket] = relationship(back_populates="events")
    __table_args__ = (Index("ix_events_ticket", "ticket_id", "ts"),)


class KBCandidate(Base):
    __tablename__ = "kb_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str | None] = mapped_column(String(40))
    ticket_id: Mapped[int | None] = mapped_column(Integer)
    submitted_by: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str | None] = mapped_column(String(20))
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[str | None] = mapped_column(String(32))
    review_note: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONText)
    published_incident_id: Mapped[str | None] = mapped_column(String(20))
    __table_args__ = (Index("ix_candidates_status", "status", "ts"),)


class AuditLog(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str | None] = mapped_column(String(32))
    actor: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str | None] = mapped_column(String(60))
    target: Mapped[str | None] = mapped_column(String(120))
    detail: Mapped[dict | None] = mapped_column(JSONText)
    __table_args__ = (Index("ix_audit_ts", "ts"), Index("ix_audit_actor", "actor", "action"))


# ---------------------------------------------------------------- Rex: troubleshooting conversations (travel with the ticket)
class RexConversation(Base):
    __tablename__ = "rex_conversations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner: Mapped[str] = mapped_column(String(64))                      # who started it
    ticket_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tickets.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="diagnosing")  # diagnosing | guiding | resolved | escalated | stuck
    title: Mapped[str | None] = mapped_column(Text)
    state: Mapped[dict | None] = mapped_column(JSONText)                  # facts, candidates, steps tried, pending question
    created_at: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[str | None] = mapped_column(String(32))

    messages: Mapped[list["RexMessage"]] = relationship(back_populates="conversation", order_by="RexMessage.id",
                                                        lazy="selectin", cascade="all, delete-orphan")
    __table_args__ = (Index("ix_rex_owner", "owner", "updated_at"), Index("ix_rex_status", "status"))


class RexMessage(Base):
    __tablename__ = "rex_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(Integer, ForeignKey("rex_conversations.id", ondelete="CASCADE"))
    ts: Mapped[str | None] = mapped_column(String(32))
    sender: Mapped[str] = mapped_column(String(10))                       # user | rex
    author: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(String(20))
    tier: Mapped[str | None] = mapped_column(String(4))
    text: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict | None] = mapped_column(JSONText)                   # quick replies, actions, candidates snapshot

    conversation: Mapped[RexConversation] = relationship(back_populates="messages")
    __table_args__ = (Index("ix_rex_messages_conv", "conversation_id", "id"),)


# ---------------------------------------------------------------- feedback loop
class QueryLog(Base):
    __tablename__ = "query_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str | None] = mapped_column(String(32))
    endpoint: Mapped[str | None] = mapped_column(String(40))
    query: Mapped[str | None] = mapped_column(Text)
    filters: Mapped[dict | None] = mapped_column(JSONText)
    top_ids: Mapped[list | None] = mapped_column(JSONText)
    confidence: Mapped[float | None] = mapped_column(Float)
    in_scope: Mapped[int | None] = mapped_column(Integer)
    model_used: Mapped[str | None] = mapped_column(String(120))
    fallback_level: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str | None] = mapped_column(String(20))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    latency_ms: Mapped[float | None] = mapped_column(Float)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (Index("ix_query_log_ts", "ts"),)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str | None] = mapped_column(String(32))
    query_log_id: Mapped[int | None] = mapped_column(Integer)
    query: Mapped[str | None] = mapped_column(Text)
    incident_id: Mapped[str | None] = mapped_column(String(20))
    rating: Mapped[str | None] = mapped_column(String(10))
    fix_worked: Mapped[str | None] = mapped_column(String(10))
    correct_incident_id: Mapped[str | None] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("ix_feedback_incident", "incident_id"), Index("ix_feedback_query_log", "query_log_id"))


class KBDraft(Base):
    __tablename__ = "kb_drafts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str | None] = mapped_column(String(32))
    query: Mapped[str | None] = mapped_column(Text)
    draft: Mapped[dict | None] = mapped_column(JSONText)
    status: Mapped[str | None] = mapped_column(String(30), default="pending_review")


WORKSPACE_TABLES = [User.__table__, Ticket.__table__, TicketEvent.__table__, KBCandidate.__table__, AuditLog.__table__,
                    RexConversation.__table__, RexMessage.__table__]
FEEDBACK_TABLES = [QueryLog.__table__, Feedback.__table__, KBDraft.__table__]


def row_dict(obj, exclude: tuple[str, ...] = ()) -> dict:
    """Column values of an ORM object as a plain dict (the shape the API returned before the ORM)."""
    return {c.key: getattr(obj, c.key) for c in obj.__mapper__.column_attrs if c.key not in exclude}
