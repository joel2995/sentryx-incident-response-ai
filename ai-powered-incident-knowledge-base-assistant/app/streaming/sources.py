"""Event sources for consumers: a Kafka consumer group, or the local append-only event log with the same semantics.

Both give at-least-once delivery: offsets are committed only after a batch has been processed, so a crash replays
the batch - processors are idempotent (the warehouse sink de-duplicates on event_id).
"""
import json
import time
from pathlib import Path
from typing import Iterator

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)


class FileSource:
    """Tails storage/events/<topic>.jsonl; per-group byte offsets in storage/events/_offsets/<group>.json."""
    kind = "file"

    def __init__(self, s: Settings, topics: list[str], group: str, directory: Path | None = None, from_beginning: bool = True):
        self.dir = Path(directory or s.events_dir)
        self.topics, self.group = topics, group
        self.offset_file = self.dir / "_offsets" / f"{group}.json"
        self.offset_file.parent.mkdir(parents=True, exist_ok=True)
        self.offsets: dict[str, int] = json.loads(self.offset_file.read_text()) if self.offset_file.exists() else {}
        if not from_beginning:
            for t in topics:
                p = self.dir / f"{t}.jsonl"
                self.offsets.setdefault(t, p.stat().st_size if p.exists() else 0)

    def poll(self, max_records: int = 500) -> list[dict]:
        out: list[dict] = []
        for t in self.topics:
            p = self.dir / f"{t}.jsonl"
            if not p.exists():
                continue
            with p.open("rb") as f:
                f.seek(self.offsets.get(t, 0))
                while len(out) < max_records:
                    line = f.readline()
                    if not line or not line.endswith(b"\n"):  # nothing new, or a line still being written
                        break
                    self.offsets[t] = f.tell()
                    try:
                        out.append({**json.loads(line), "_topic": t})
                    except json.JSONDecodeError:
                        log.warning(f"skipping corrupt event line in {p.name}")
        out.sort(key=lambda e: e.get("ts") or "")
        return out

    def commit(self) -> None:
        self.offset_file.write_text(json.dumps(self.offsets))

    def lag(self) -> dict[str, int]:
        """Bytes not yet consumed per topic."""
        return {t: max(0, (self.dir / f"{t}.jsonl").stat().st_size - self.offsets.get(t, 0))
                for t in self.topics if (self.dir / f"{t}.jsonl").exists()}

    def close(self) -> None:
        self.commit()


class KafkaSource:
    kind = "kafka"

    def __init__(self, s: Settings, topics: list[str], group: str, from_beginning: bool = True):
        from kafka import KafkaConsumer

        self.consumer = KafkaConsumer(
            *topics, bootstrap_servers=[b.strip() for b in s.kafka_bootstrap_servers.split(",")], group_id=group,
            client_id=f"{group}-consumer", auto_offset_reset="earliest" if from_beginning else "latest",
            enable_auto_commit=False, value_deserializer=lambda b: json.loads(b.decode("utf-8")))
        self.group = group

    def poll(self, max_records: int = 500) -> list[dict]:
        batch = self.consumer.poll(timeout_ms=1000, max_records=max_records)
        out = [{**r.value, "_topic": r.topic, "_partition": r.partition, "_offset": r.offset} for recs in batch.values() for r in recs]
        out.sort(key=lambda e: e.get("ts") or "")
        return out

    def commit(self) -> None:
        self.consumer.commit()

    def lag(self) -> dict[str, int]:
        try:
            parts = self.consumer.assignment()
            ends = self.consumer.end_offsets(list(parts))
            return {f"{tp.topic}[{tp.partition}]": ends[tp] - self.consumer.position(tp) for tp in parts}
        except Exception:  # noqa: BLE001
            return {}

    def close(self) -> None:
        self.consumer.close()


def open_source(s: Settings, topics: list[str], group: str, from_beginning: bool = True):
    if s.event_bus.lower() == "kafka":
        try:
            return KafkaSource(s, topics, group, from_beginning)
        except Exception as e:  # noqa: BLE001
            log.warning(f"Kafka unavailable ({type(e).__name__}); consuming the local event log instead")
    return FileSource(s, topics, group, from_beginning=from_beginning)


def batches(source, follow: bool, idle_polls_to_stop: int = 2, poll_interval_s: float = 1.0) -> Iterator[list[dict]]:
    """Yield batches; in follow mode yield [] when idle (so time-based checks still run)."""
    idle = 0
    while True:
        batch = source.poll()
        if batch:
            idle = 0
            yield batch
            continue
        idle += 1
        if not follow and idle >= idle_polls_to_stop:
            return
        yield []
        if source.kind == "file":
            time.sleep(poll_interval_s)
