"""ORM foundation: declarative base, engine factory and a JSON-in-text column type.

The same models run on SQLite (local default: one file, no server) and on Postgres / Oracle / SQL Server in
production - only DATABASE_URL changes. SQLite gets the pragmas it needs for a web app: WAL (readers never block
the writer), a busy timeout, and enforced foreign keys.
"""
import json
from pathlib import Path

from sqlalchemy import Engine, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class JSONText(TypeDecorator):
    """JSON stored as TEXT: portable across every database, and identical to the pre-ORM on-disk format."""
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else json.dumps(value, default=str)

    def process_result_value(self, value, dialect):
        if value in (None, ""):
            return None
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value


def to_url(target: str | Path) -> str:
    """Accept a SQLAlchemy URL or a plain file path (tests and legacy callers pass paths)."""
    t = str(target)
    return t if "://" in t else f"sqlite:///{Path(t).as_posix()}"


_engines: dict[str, Engine] = {}


def make_engine(target: str | Path) -> Engine:
    url = to_url(target)
    if url in _engines:
        return _engines[url]
    is_sqlite = url.startswith("sqlite")
    if is_sqlite and ":memory:" not in url:
        Path(url.split("///", 1)[1]).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True, pool_pre_ping=not is_sqlite,
                           connect_args={"check_same_thread": False, "timeout": 15} if is_sqlite else {})
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    _engines[url] = engine
    return engine
