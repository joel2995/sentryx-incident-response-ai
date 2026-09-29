"""Schema bootstrap and migrations.

  ensure_schema(engine, tables)  create missing tables, add missing nullable columns and missing indexes - safe on
                                 databases created by older versions (no data is touched)
  init_database(settings)        the app's single operational database (DATABASE_URL): ensure the full schema,
                                 import the legacy feedback.db once, and stamp the Alembic revision so future schema
                                 changes go through `alembic upgrade head`
"""
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, inspect, text

from app.core.logging import get_logger
from app.db.base import Base, make_engine, to_url

log = get_logger(__name__)
ROOT = Path(__file__).resolve().parents[2]


def ensure_schema(engine: Engine, tables=None) -> None:
    tables = tables or list(Base.metadata.sorted_tables)
    Base.metadata.create_all(engine, tables=tables, checkfirst=True)
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing and col.nullable and not col.primary_key:   # e.g. users.tier, query_log.trace_id
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {col.type.compile(engine.dialect)}'))
                    log.info(f"schema: added column {table.name}.{col.name}")
    for table in tables:
        for index in table.indexes:
            index.create(engine, checkfirst=True)


def _import_legacy_feedback(engine: Engine, legacy: Path) -> None:
    """Pre-ORM installs kept feedback in a second SQLite file. Copy it into the operational database once."""
    if not legacy.exists() or not engine.url.drivername.startswith("sqlite"):
        return
    with engine.connect() as conn:
        if conn.execute(text("SELECT COUNT(*) FROM query_log")).scalar() or conn.execute(text("SELECT COUNT(*) FROM feedback")).scalar():
            return
    engine.dispose()  # release pooled connections so the copy has the file to itself
    main = sqlite3.connect(engine.url.database, timeout=30)
    try:
        main.execute("ATTACH DATABASE ? AS legacy", (str(legacy),))
        for table in ("query_log", "feedback", "kb_drafts"):
            src = {r[1] for r in main.execute(f"PRAGMA legacy.table_info({table})")}
            dst = {r[1] for r in main.execute(f"PRAGMA main.table_info({table})")}
            cols = ", ".join(sorted(src & dst))
            if cols:
                n = main.execute(f"INSERT INTO main.{table} ({cols}) SELECT {cols} FROM legacy.{table}").rowcount
                log.info(f"migrated {n} rows of {table} from {legacy.name}")
        main.commit()
        main.execute("DETACH DATABASE legacy")
    finally:
        main.close()
    backup = legacy.with_name(f"{legacy.name}.migrated-{datetime.now():%Y%m%d%H%M%S}")
    shutil.move(str(legacy), str(backup))
    for suffix in ("-wal", "-shm"):
        side = legacy.with_name(legacy.name + suffix)
        if side.exists():
            side.unlink()
    log.info(f"legacy {legacy.name} imported and kept as {backup.name}")


def _stamp_alembic(url: str) -> None:
    ini = ROOT / "alembic.ini"
    if not ini.exists():
        return
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = make_engine(url)
    if not inspect(engine).has_table("alembic_version"):
        command.stamp(cfg, "head")  # schema was created from the models above: record it as the current revision


def init_database(s) -> Engine:
    from app.db import models  # noqa: F401  (register every model on Base.metadata)

    url = to_url(s.database_url)
    engine = make_engine(url)
    ensure_schema(engine)
    if url == to_url(s.storage_dir / "workspace.db"):
        _import_legacy_feedback(engine, s.storage_dir / "feedback.db")
    try:
        _stamp_alembic(url)
    except Exception as e:  # noqa: BLE001 - migrations tooling must never block start-up
        log.warning(f"alembic stamp skipped: {e}")
    return engine
