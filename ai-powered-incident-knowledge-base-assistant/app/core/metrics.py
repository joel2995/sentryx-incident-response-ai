"""Prometheus metrics (no-op fallback if prometheus_client is unavailable)."""
try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

    REQUESTS = Counter("ikb_http_requests_total", "HTTP requests", ["path", "method", "status"])
    LATENCY = Histogram("ikb_http_latency_seconds", "HTTP latency", ["path"])
    STAGE_LATENCY = Histogram("ikb_stage_latency_seconds", "Pipeline stage latency", ["stage"])
    LLM_CALLS = Counter("ikb_llm_calls_total", "LLM calls", ["model", "outcome", "fallback_level"])
    LLM_TOKENS = Counter("ikb_llm_tokens_total", "LLM tokens", ["model", "kind"])
    FEEDBACK = Counter("ikb_feedback_total", "Feedback events", ["rating"])
    ENABLED = True
except ImportError:  # pragma: no cover
    ENABLED = False

    class _Noop:
        def labels(self, *a, **k):
            return self

        def inc(self, *a, **k):
            pass

        def observe(self, *a, **k):
            pass

    REQUESTS = LATENCY = STAGE_LATENCY = LLM_CALLS = LLM_TOKENS = FEEDBACK = _Noop()
    CONTENT_TYPE_LATEST = "text/plain"

    def generate_latest():
        return b"# prometheus_client not installed\n"
