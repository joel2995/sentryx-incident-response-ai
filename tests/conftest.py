import json
import os
import sys
import tempfile
from pathlib import Path

import pytest
from pydantic import SecretStr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Tests never touch the real operational database: point DATABASE_URL at a throwaway SQLite file before settings load.
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(prefix='resolvex-tests-')).as_posix()}/ops.db"
# ...and never real external services, whatever keys the developer's .env holds (environment variables override .env):
# no traces uploaded to LangSmith, no calls to the OpenAI gateway (tests that need an LLM inject a fake transport)
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LLM_GATEWAY_API_KEY"] = ""

from app.core.config import get_settings  # noqa: E402
from app.feedback.store import FeedbackStore  # noqa: E402
from app.llm.openrouter_client import OpenRouterClient  # noqa: E402


class FakeTransport:
    """Scriptable stand-in for OpenRouter. `script` is a list of callables/exceptions consumed per call."""

    def __init__(self, script=None, default=None):
        self.script = list(script or [])
        self.default = default
        self.calls = []

    def __call__(self, models, messages, **kw):
        self.calls.append(models)
        step = self.script.pop(0) if self.script else self.default
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(models, messages)
        return {"text": step, "model": models[0], "prompt_tokens": 100, "completion_tokens": 50}


def grounded_llm(models, messages):
    """Fake LLM that answers with steps citing the first incident id in the context."""
    user = messages[-1]["content"]
    ids = [t.strip("[]") for t in user.split() if t.startswith("[INC-")]
    body = {"summary": "Clear the blocking sessions.", "likely_root_causes": [{"root_cause": "locks", "evidence": ids[:1]}],
            "steps": [{"action": "Identify blocking sessions", "citations": ids[:1]},
                      {"action": "Kill the blocker after impact check", "citations": ids[:2]}],
            "workaround": "Kill the blocker", "escalate": False, "escalation_reason": None, "confidence": 0.8}
    return {"text": json.dumps(body), "model": models[0], "prompt_tokens": 500, "completion_tokens": 120}


@pytest.fixture(scope="session", autouse=True)
def _isolated_event_bus(tmp_path_factory):
    """Events produced by tests go to a temporary event log, never to storage/events or a real Kafka."""
    from app.events.bus import FileBus, set_bus
    bus = FileBus(get_settings(), tmp_path_factory.mktemp("events"))
    set_bus(bus)
    yield bus
    set_bus(None)


@pytest.fixture(scope="session")
def engine(tmp_path_factory):
    import app.engine as eng_mod
    from app.engine import Engine

    e = Engine()
    e.set_feedback_store(FeedbackStore(tmp_path_factory.mktemp("fb") / "feedback.db"))
    # never call the real OpenRouter from tests (no quota use, no network dependency); tests that need an LLM inject a fake
    e.set_llm(OpenRouterClient(get_settings().model_copy(update={"llm_mode": "offline"})))
    eng_mod._engine = e  # share with the API tests
    return e


@pytest.fixture
def fake_llm_factory():
    def make(**kw):
        # OpenRouter-only chain, independent of the developer's .env (the gateway has its own tests)
        s = get_settings().model_copy(update={"llm_max_retries": 1, "llm_circuit_failures": 3,
                                              "llm_gateway_api_key": SecretStr("")})
        t = FakeTransport(**kw)
        return OpenRouterClient(s, transport=t), t
    return make


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """The API rate limiter is process-wide; reset it so one test's traffic never throttles the next."""
    from app.core.security import rate_limiter
    rate_limiter.hits.clear()
    yield
