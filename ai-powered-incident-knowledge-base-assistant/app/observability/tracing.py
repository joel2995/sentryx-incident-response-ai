"""LangSmith tracing: one trace per question, with a span per pipeline stage.

  resolve (chain)
   ├─ hybrid_retrieval (retriever)   BM25 + dense + RRF + rerank, with scores
   ├─ triage (tool)
   ├─ openrouter_completion (llm)    model chosen, fallback level, tokens, latency
   └─ ...                            the LangGraph agent workflow is traced automatically (LangChain callbacks)

Enabled with LANGSMITH_TRACING=true + LANGSMITH_API_KEY. When disabled every decorator is a no-op.
Privacy: inputs and outputs pass through the guardrail masker before upload, so no secrets/personal data reach
LangSmith, and large objects (dataframes, hit lists) are summarised. Human feedback given in the UI is attached to
the trace of the answer it rates (see feedback_to_langsmith).
"""
import os
import threading
from typing import Any, Callable

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

log = get_logger(__name__)
_state = {"enabled": False, "project": None, "error": None, "feedback_sent": 0}

try:
    from langsmith import traceable as _ls_traceable
    from langsmith.run_helpers import get_current_run_tree
    AVAILABLE = True
except Exception:  # noqa: BLE001 - langsmith is optional
    AVAILABLE = False


def configure(s: Settings | None = None) -> dict:
    """Export the LangSmith environment variables (read by langsmith and by LangChain/LangGraph callbacks)."""
    s = s or get_settings()
    key = s.langsmith_api_key.get_secret_value().strip()
    on = bool(s.langsmith_tracing and key and AVAILABLE)
    if on:
        # uploads go over HTTPS: trust the OS certificate store (corporate proxies / antivirus TLS inspection)
        from app.core.net import use_system_certificates
        use_system_certificates()
        os.environ.update({"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": key, "LANGSMITH_PROJECT": s.langsmith_project,
                           "LANGSMITH_ENDPOINT": s.langsmith_endpoint})
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
    _state.update(enabled=on, project=s.langsmith_project if on else None,
                  error=None if on or not s.langsmith_tracing else ("langsmith not installed" if not AVAILABLE else "no LANGSMITH_API_KEY"))
    if on:
        log.info(f"LangSmith tracing on (project {s.langsmith_project})")
    return status()


def status() -> dict:
    return {"available": AVAILABLE, **_state}


# ---------------------------------------------------------------- privacy-preserving serialisation
def _scrub(v: Any, depth: int = 0) -> Any:
    from app.core.guardrails import mask_sensitive

    if depth > 4:
        return "…"
    if isinstance(v, str):
        return mask_sensitive(v)[0][:4000]
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, dict):
        return {str(k): _scrub(x, depth + 1) for k, x in list(v.items())[:50] if k not in ("self", "df", "engine")}
    if isinstance(v, (list, tuple)):
        return [_scrub(x, depth + 1) for x in list(v)[:20]]
    if hasattr(v, "model_dump"):
        return _scrub(v.model_dump(), depth + 1)
    return f"<{type(v).__name__}>"


def _inputs(d: dict) -> dict:
    return _scrub({k: v for k, v in d.items() if k != "self"})


def _outputs(o: Any) -> dict:
    return {"output": _scrub(o)}


def traceable(run_type: str = "chain", name: str | None = None,
              process_outputs: Callable[[Any], dict] | None = None) -> Callable:
    """langsmith.traceable with masking; a transparent no-op when langsmith is missing."""
    if not AVAILABLE:
        return lambda f: f
    fn = process_outputs or _outputs
    safe = lambda r: fn(r) if r is not None else {}  # noqa: E731 - a failed call (exception) has no output to summarise
    return _ls_traceable(run_type=run_type, name=name, process_inputs=_inputs, process_outputs=safe)


def current_trace_id() -> str | None:
    if not (AVAILABLE and _state["enabled"]):
        return None
    try:
        rt = get_current_run_tree()
        return str(rt.trace_id or rt.id) if rt else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- human feedback -> LangSmith
SCORES = {"up": 1.0, "down": 0.0, "yes": 1.0, "partly": 0.5, "no": 0.0}


def feedback_to_langsmith(trace_id: str | None, rating: str | None, fix_worked: str | None, comment: str | None = None) -> None:
    """Attach UI feedback to the answer's trace (background thread: never slows the request)."""
    if not (trace_id and _state["enabled"]):
        return

    def send():
        try:
            from langsmith import Client

            client = Client()
            if rating:
                client.create_feedback(trace_id, key="user_rating", score=SCORES[rating], comment=comment)
            if fix_worked:
                client.create_feedback(trace_id, key="fix_worked", score=SCORES[fix_worked])
            _state["feedback_sent"] += 1
        except Exception as e:  # noqa: BLE001
            log.warning(f"LangSmith feedback failed: {e}")

    threading.Thread(target=send, daemon=True).start()
