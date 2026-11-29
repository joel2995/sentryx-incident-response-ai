"""Stream processors. Each takes events and may emit alert events; all are pure Python and unit-tested.

  WarehouseSink          every event -> warehouse.db `stream_events` (idempotent on event_id) - feeds the SQL analytics
  MajorIncidentDetector  sliding event-time window of new tickets per category; a burst well above the category's
                         normal rate raises alert.major_incident (ITIL major-incident management)
  SlaMonitor             tracks open tickets against their SLA deadline; raises alert.sla_at_risk at 80% of the
                         target and alert.sla_breached when the deadline passes, each once per ticket
"""
import json
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

Alert = tuple[str, dict, str | None]  # (event_type, data, key)


def parse_ts(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def event_time(ev: dict) -> datetime:
    """Business time of the event (created_at for replayed history), else the publish timestamp."""
    data = ev.get("data") or {}
    return parse_ts(data.get("event_time")) or parse_ts(ev.get("ts")) or datetime.now(timezone.utc)


class WarehouseSink:
    name = "warehouse-sink"

    def __init__(self, db: Path):
        self.db, self.written = Path(db), 0
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE IF NOT EXISTS stream_events (event_id TEXT PRIMARY KEY, ts TEXT, event_time TEXT, topic TEXT, "
                      "type TEXT, key TEXT, source TEXT, data TEXT)")
            c.execute("CREATE INDEX IF NOT EXISTS ix_stream_events_type ON stream_events(type, event_time)")
        self._buf: list[tuple] = []

    def handle(self, ev: dict) -> list[Alert]:
        self._buf.append((ev.get("event_id"), ev.get("ts"), event_time(ev).isoformat(timespec="seconds"), ev.get("_topic"),
                          ev.get("type"), ev.get("key"), ev.get("source"), json.dumps(ev.get("data") or {}, default=str)))
        return []

    def flush(self) -> None:
        if not self._buf:
            return
        with sqlite3.connect(self.db) as c:
            cur = c.executemany("INSERT OR IGNORE INTO stream_events VALUES (?,?,?,?,?,?,?,?)", self._buf)
            self.written += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        self._buf.clear()

    def tick(self, now: datetime) -> list[Alert]:
        return []

    def stats(self) -> dict:
        return {"written": self.written}


class MajorIncidentDetector:
    name = "major-incident-detector"

    def __init__(self, window_min: int = 60, min_count: int = 10, factor: float = 4.0):
        self.window = timedelta(minutes=window_min)
        self.min_count, self.factor = min_count, factor
        self.recent: dict[str, deque] = defaultdict(deque)          # category -> (time, ticket) in the window
        self.first_seen: dict[str, datetime] = {}
        self.total: dict[str, int] = defaultdict(int)
        self.cooldown_until: dict[str, datetime] = {}
        self.alerts = 0

    def handle(self, ev: dict) -> list[Alert]:
        if ev.get("type") != "ticket.created":
            return []
        d = ev.get("data") or {}
        cat, t = d.get("category") or "unknown", event_time(ev)
        q = self.recent[cat]
        q.append((t, d.get("number")))
        while q and t - q[0][0] > self.window:
            q.popleft()
        self.first_seen.setdefault(cat, t)
        self.total[cat] += 1
        windows_seen = max(1.0, (t - self.first_seen[cat]) / self.window)
        normal = (self.total[cat] - len(q)) / max(1.0, windows_seen - 1) if windows_seen > 1 else 0.0
        threshold = max(self.min_count, self.factor * normal)
        if len(q) >= threshold and t >= self.cooldown_until.get(cat, t - timedelta(seconds=1)):
            self.cooldown_until[cat] = t + self.window
            self.alerts += 1
            return [("alert.major_incident", {
                "category": cat, "tickets_in_window": len(q), "window_minutes": int(self.window.total_seconds() // 60),
                "normal_per_window": round(normal, 2), "threshold": round(threshold, 1), "event_time": t.isoformat(),
                "tickets": [n for _, n in list(q)[-10:]],
                "message": f"{len(q)} new '{cat}' tickets within {int(self.window.total_seconds() // 60)} min "
                           f"(normal ~{normal:.1f}) - possible major incident"}, cat)]
        return []

    def tick(self, now: datetime) -> list[Alert]:
        return []

    def stats(self) -> dict:
        return {"alerts": self.alerts, "categories_tracked": len(self.total)}


class SlaMonitor:
    name = "sla-monitor"

    def __init__(self, warn_fraction: float = 0.8):
        self.warn_fraction = warn_fraction
        self.open: dict[str, dict] = {}
        self.warned: set[str] = set()
        self.breached: set[str] = set()
        self.alerts = 0

    def handle(self, ev: dict) -> list[Alert]:
        t, d = ev.get("type", ""), ev.get("data") or {}
        num = d.get("number")
        if not num or not t.startswith("ticket."):
            return []
        if t == "ticket.created":
            created = parse_ts(d.get("created_at")) or event_time(ev)
            due = parse_ts(d.get("sla_due_at")) or created + timedelta(hours=float(d.get("sla_target_hrs") or 24))
            self.open[num] = {"created": created, "due": due, "priority": d.get("priority"), "category": d.get("category"),
                              "tier": d.get("support_tier"), "assignee": d.get("assignee")}
        elif d.get("status") in ("resolved", "closed") or t in ("ticket.resolved", "ticket.closed"):
            self.open.pop(num, None)
        elif num in self.open:
            self.open[num].update(tier=d.get("support_tier") or self.open[num]["tier"], assignee=d.get("assignee") or self.open[num]["assignee"])
        return []

    def tick(self, now: datetime) -> list[Alert]:
        out: list[Alert] = []
        for num, o in list(self.open.items()):
            total = (o["due"] - o["created"]).total_seconds() or 1
            used = (now - o["created"]).total_seconds() / total
            base = {"number": num, "priority": o["priority"], "category": o["category"], "tier": o["tier"],
                    "assignee": o["assignee"], "sla_due_at": o["due"].isoformat(), "event_time": now.isoformat()}
            if now > o["due"] and num not in self.breached:
                self.breached.add(num)
                out.append(("alert.sla_breached", {**base, "message": f"{num} ({o['priority']}) breached its SLA"}, num))
            elif used >= self.warn_fraction and num not in self.warned and num not in self.breached:
                self.warned.add(num)
                out.append(("alert.sla_at_risk", {**base, "sla_used_pct": round(used * 100),
                                                  "message": f"{num} ({o['priority']}) has used {used:.0%} of its SLA"}, num))
        self.alerts += len(out)
        return out

    def stats(self) -> dict:
        return {"alerts": self.alerts, "open_tracked": len(self.open), "breached": len(self.breached)}
