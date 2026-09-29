"""Replay producer: stream real historical ServiceNow tickets into the event bus as if they were happening live.

  python -m app.streaming.replay --limit 2000               # as fast as possible
  python -m app.streaming.replay --limit 500 --rate 50      # 50 events/second (watch the consumers react)

Reads the cleaned ITSM table from the warehouse (run `python -m pipelines.itsm_etl` first) and emits, in event-time
order, ticket.created at Open_Time and ticket.resolved at Resolved_Time. Each ticket gets an SLA deadline from its
priority, so the SLA monitor and the major-incident detector can be demonstrated on real volumes and bursts.
"""
import argparse
import sqlite3
import time
from datetime import timedelta

import pandas as pd

from app.core.config import get_settings
from app.events.bus import get_bus

SLA_HOURS = {1: 4, 2: 8, 3: 24, 4: 72, 5: 120}  # ITSM priority 1..5 -> resolution target


def load_tickets(limit: int, start: str | None) -> pd.DataFrame:
    db = get_settings().storage_dir / "warehouse.db"
    with sqlite3.connect(db) as c:
        df = pd.read_sql("SELECT incident_id, priority, ci_subcat, ci_cat, category, open_time, resolved_time FROM itsm_clean "
                         "WHERE open_time IS NOT NULL", c, parse_dates=["open_time", "resolved_time"])
    df = df.sort_values("open_time")
    if start:
        df = df[df["open_time"] >= pd.Timestamp(start)]
    return df.head(limit)


def events_for(df: pd.DataFrame) -> list[tuple[pd.Timestamp, str, dict, str]]:
    out = []
    for r in df.itertuples():
        p = int(r.priority) if pd.notna(r.priority) else 4
        target = SLA_HOURS.get(p, 72)
        created = r.open_time.tz_localize("UTC")
        base = {"number": r.incident_id, "priority": f"P{min(p, 4)}", "category": r.ci_subcat or r.ci_cat or "unknown",
                "support_tier": "L1", "sla_target_hrs": target, "created_at": created.isoformat(),
                "sla_due_at": (created + timedelta(hours=target)).isoformat(), "replay": True}
        out.append((created, "ticket.created", {**base, "status": "open", "event_time": created.isoformat()}, r.incident_id))
        if pd.notna(r.resolved_time) and r.resolved_time >= r.open_time:
            res = r.resolved_time.tz_localize("UTC")
            out.append((res, "ticket.resolved", {**base, "status": "resolved", "resolved_at": res.isoformat(),
                                                  "event_time": res.isoformat()}, r.incident_id))
    return sorted(out, key=lambda x: x[0])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=2000, help="number of historical tickets to replay")
    ap.add_argument("--start", help="replay tickets opened on/after this date (YYYY-MM-DD)")
    ap.add_argument("--rate", type=float, default=0, help="events per second (0 = as fast as possible)")
    a = ap.parse_args()
    bus = get_bus()
    evs = events_for(load_tickets(a.limit, a.start))
    for _, etype, data, key in evs:
        bus.publish(etype, {**data, "source_system": "servicenow-replay"}, key)
        if a.rate:
            time.sleep(1 / a.rate)
    bus.flush()
    print({"replayed_tickets": a.limit, "events": len(evs), "bus": bus.status()})


if __name__ == "__main__":
    main()
