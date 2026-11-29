"""Ship structured WARNING+ logs to the event bus (<prefix>.logs) - central log collection over Kafka.

Enabled with STREAM_LOGS=true. Records produced by the bus itself are skipped (no feedback loop).
"""
import logging

from app.core.logging import request_id_var


class EventBusLogHandler(logging.Handler):
    def __init__(self, level: int = logging.WARNING):
        super().__init__(level)

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(("app.events", "kafka")):
            return
        try:
            from app.events.bus import publish

            data = {"level": record.levelname, "logger": record.name, "msg": record.getMessage(),
                    "request_id": request_id_var.get(), **(getattr(record, "extra_fields", None) or {})}
            if record.exc_info:
                data["exc"] = logging.Formatter().formatException(record.exc_info)[-2000:]
            publish(f"log.{record.levelname.lower()}", data, key=record.name)
        except Exception:  # noqa: BLE001 - logging must never raise
            pass


def install(level: int = logging.WARNING) -> None:
    root = logging.getLogger()
    if not any(isinstance(h, EventBusLogHandler) for h in root.handlers):
        root.addHandler(EventBusLogHandler(level))
