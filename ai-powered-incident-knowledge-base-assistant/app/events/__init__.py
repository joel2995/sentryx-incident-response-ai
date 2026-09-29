"""Domain events (producer side). See app/events/bus.py and app/streaming/ for the consumers."""
from app.events.bus import get_bus, publish, set_bus  # noqa: F401
