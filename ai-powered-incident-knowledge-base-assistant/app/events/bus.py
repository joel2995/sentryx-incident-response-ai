"""Event bus - the producer side of the streaming architecture.

Every important thing that happens in the service is published as an immutable event:
  ticket.created / claimed / escalated / resolved   -> <prefix>.tickets
  kb.proposed / approved / rejected / published     -> <prefix>.knowledge
  query.search / query.resolve (telemetry)          -> <prefix>.queries
  feedback.given                                    -> <prefix>.feedback
  guardrail.blocked / guardrail.masked              -> <prefix>.guardrails
  audit.*                                           -> <prefix>.audit
  alert.* (raised by stream consumers)              -> <prefix>.alerts
  log.* (WARNING+ structured logs, optional)        -> <prefix>.logs

Backends (EVENT_BUS):
  kafka - Apache Kafka via kafka-python (keyed messages, acks=1, batching). If the broker is unreachable the
          bus degrades to the file log instead of failing the request (events are never lost, never block users).
  file  - default: one append-only JSONL log per topic in storage/events/ - the same semantics (ordered, replayable,
          consumer offsets) without running a broker, so the consumers and analytics work on a laptop.
  off   - drop events.
Publishing never raises: an event pipeline must not take the incident service down.
"""
import json
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

TOPIC_OF = {"ticket": "tickets", "kb": "knowledge", "query": "queries", "feedback": "feedback", "guardrail": "guardrails",
            "audit": "audit", "alert": "alerts", "log": "logs"}
TOPICS = sorted(set(TOPIC_OF.values()))


def topic_for(event_type: str, prefix: str) -> str:
    return f"{prefix}.{TOPIC_OF.get(event_type.split('.', 1)[0], 'audit')}"


def make_event(event_type: str, data: dict, key: str | None = None, source: str = "incident-kb-api") -> dict:
    return {"event_id": uuid.uuid4().hex, "type": event_type, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "source": source, "key": key, "data": data}


class _BaseBus:
    backend = "off"

    def __init__(self, s: Settings):
        self.prefix = s.kafka_topic_prefix
        self.published: Counter = Counter()
        self.errors = 0

    def publish(self, event_type: str, data: dict, key: str | None = None) -> dict | None:
        ev = make_event(event_type, data, key)
        topic = topic_for(event_type, self.prefix)
        try:
            self._send(topic, ev)
            self.published[topic] += 1
        except Exception as e:  # noqa: BLE001 - never propagate
            self.errors += 1
            log.warning(f"event publish failed ({type(e).__name__}: {e})")
        return ev

    def _send(self, topic: str, ev: dict) -> None:
        pass

    def flush(self) -> None:
        pass

    def status(self) -> dict:
        return {"backend": self.backend, "published": dict(self.published), "errors": self.errors, "prefix": self.prefix}


class NullBus(_BaseBus):
    pass


class FileBus(_BaseBus):
    backend = "file"

    def __init__(self, s: Settings, directory: Path | None = None):
        super().__init__(s)
        self.dir = Path(directory or s.events_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def path(self, topic: str) -> Path:
        return self.dir / f"{topic}.jsonl"

    def _send(self, topic: str, ev: dict) -> None:
        line = json.dumps(ev, default=str, ensure_ascii=False)
        with self._lock, self.path(topic).open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def status(self) -> dict:
        sizes = {}
        for p in sorted(self.dir.glob("*.jsonl")):
            with p.open("rb") as f:
                sizes[p.stem] = sum(1 for _ in f)
        return {**super().status(), "directory": str(self.dir), "topic_sizes": sizes,
                "degraded_from": getattr(self, "degraded_from", None)}


class KafkaBus(_BaseBus):
    backend = "kafka"

    def __init__(self, s: Settings, fallback: FileBus):
        super().__init__(s)
        from kafka import KafkaProducer

        self.bootstrap = s.kafka_bootstrap_servers
        self.fallback = fallback
        self.producer = KafkaProducer(
            bootstrap_servers=[b.strip() for b in s.kafka_bootstrap_servers.split(",")], client_id="incident-kb-api",
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if k else None,
            acks=1, linger_ms=20, retries=3, request_timeout_ms=5000, max_block_ms=3000)
        self.delivered = 0

    def _send(self, topic: str, ev: dict) -> None:
        fut = self.producer.send(topic, value=ev, key=ev.get("key"))  # same key -> same partition -> per-ticket ordering
        fut.add_callback(self._ok)
        fut.add_errback(lambda e: self._failed(topic, ev, e))

    def _ok(self, _meta) -> None:
        self.delivered += 1

    def _failed(self, topic: str, ev: dict, err) -> None:
        """Delivery failed after retries: keep the event in the local log (dead-letter) so a consumer can replay it."""
        self.errors += 1
        log.warning(f"kafka delivery failed for {topic}: {err}; kept in local event log")
        self.fallback._send(topic, ev)

    def flush(self) -> None:
        try:
            self.producer.flush(timeout=5)
        except Exception:  # noqa: BLE001
            pass

    def status(self) -> dict:
        try:
            connected = bool(self.producer.bootstrap_connected())
        except Exception:  # noqa: BLE001
            connected = False
        return {**super().status(), "bootstrap_servers": self.bootstrap, "connected": connected, "delivered": self.delivered}


_bus: _BaseBus | None = None
_lock = threading.Lock()


def build_bus(s: Settings | None = None) -> _BaseBus:
    s = s or get_settings()
    kind = s.event_bus.lower().strip()
    if kind == "off":
        return NullBus(s)
    file_bus = FileBus(s)
    if kind == "kafka":
        try:
            bus = KafkaBus(s, file_bus)
            log.info(f"event bus: kafka at {s.kafka_bootstrap_servers}")
            return bus
        except Exception as e:  # noqa: BLE001 - NoBrokersAvailable, import errors, ...
            log.warning(f"Kafka unavailable at {s.kafka_bootstrap_servers} ({type(e).__name__}); using the local event log")
            file_bus.degraded_from = "kafka"
    return file_bus


def get_bus() -> _BaseBus:
    global _bus
    if _bus is None:
        with _lock:
            if _bus is None:
                _bus = build_bus()
    return _bus


def set_bus(bus: _BaseBus | None) -> None:
    """Swap the bus (tests, or reconfiguration)."""
    global _bus
    _bus = bus


def publish(event_type: str, data: dict, key: str | None = None) -> dict | None:
    try:
        return get_bus().publish(event_type, data, key)
    except Exception:  # noqa: BLE001
        return None
