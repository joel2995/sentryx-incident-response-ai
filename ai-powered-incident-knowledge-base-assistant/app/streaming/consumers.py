"""Run the stream consumers.

  python -m app.streaming.consumers                       # process everything available, then stop
  python -m app.streaming.consumers --follow              # keep consuming (a long-running service)
  python -m app.streaming.consumers --processors sla,major --clock event   # for replayed history

With EVENT_BUS=kafka this is a Kafka consumer group (one group per processor set, offsets committed after each
batch); otherwise it tails the local event log with the same semantics. Alerts are published back to the bus
(<prefix>.alerts), where the admin console and the warehouse sink pick them up.
"""
import argparse
import signal
from datetime import datetime, timezone

from app.core.config import get_settings
from app.core.logging import get_logger, log_event, setup_logging
from app.events.bus import TOPICS, get_bus
from app.streaming.processors import MajorIncidentDetector, SlaMonitor, WarehouseSink, event_time
from app.streaming.sources import batches, open_source

log = get_logger("streaming")
PROCESSORS = {"warehouse": lambda s: WarehouseSink(s.storage_dir / "warehouse.db"),
              "major": lambda s: MajorIncidentDetector(), "sla": lambda s: SlaMonitor()}


def run(processors: list[str], follow: bool = False, clock: str = "wall", from_beginning: bool = True,
        group: str | None = None, settings=None) -> dict:
    s = settings or get_settings()
    procs = [PROCESSORS[p](s) for p in processors]
    topics = [f"{s.kafka_topic_prefix}.{t}" for t in TOPICS]
    group = group or f"{s.kafka_topic_prefix}-{'-'.join(processors)}"
    source = open_source(s, topics, group, from_beginning)
    bus = get_bus()
    watermark = None
    counts = {"events": 0, "alerts": 0}
    stop = {"flag": False}
    if follow:
        signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    log.info(f"consumer group {group} ({source.kind}) processing {', '.join(p.name for p in procs)}")
    try:
        for batch in batches(source, follow):
            alerts = []
            for ev in batch:
                counts["events"] += 1
                t = event_time(ev)
                watermark = t if watermark is None or t > watermark else watermark
                for p in procs:
                    alerts += p.handle(ev)
            now = watermark if clock == "event" and watermark else datetime.now(timezone.utc)
            for p in procs:
                alerts += p.tick(now)
                if hasattr(p, "flush"):
                    p.flush()
            for etype, data, key in alerts:
                bus.publish(etype, data, key)
                log_event(log, "alert", type=etype, message=data.get("message"))
            counts["alerts"] += len(alerts)
            source.commit()  # at-least-once: commit only after the batch is processed
            if stop["flag"]:
                break
    finally:
        source.close()
        bus.flush()
    return {"group": group, "source": source.kind, **counts, "processors": {p.name: p.stats() for p in procs}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--processors", default="warehouse,major,sla", help="comma list of: " + ", ".join(PROCESSORS))
    ap.add_argument("--follow", action="store_true", help="keep running and wait for new events")
    ap.add_argument("--clock", choices=["wall", "event"], default="wall",
                    help="SLA checks against the wall clock (live) or event time (replayed history)")
    ap.add_argument("--latest", action="store_true", help="start from new events only (default: from the beginning)")
    ap.add_argument("--group", help="consumer group id (default derived from the processors)")
    a = ap.parse_args()
    setup_logging(get_settings().log_level)
    print(run([p.strip() for p in a.processors.split(",") if p.strip()], a.follow, a.clock, not a.latest, a.group))


if __name__ == "__main__":
    main()
