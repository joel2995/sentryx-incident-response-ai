"""LLM client with layered fallback (course OpenAI gateway + OpenRouter).

L0  response cache (prompt+model hash)                      -> fallback_level 0, mode "cache"
L1  first model of the chain, retried with backoff: the OpenAI gateway (gpt-4o-mini) when LLM_GATEWAY_API_KEY is set,
    otherwise OpenRouter with native `models=[primary, *fallbacks]` routing
L2  app-side chain: each remaining model called individually (the OpenRouter models, when OPENROUTER_API_KEY is set)
L3  caller-supplied deterministic fallback (ML answer selector)  -> mode "extractive"
A circuit breaker skips L1/L2 for a cooldown after repeated failures, so a dead provider
does not add 20s timeouts to every request.
"""
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.core.guardrails import egress_filter
from app.core.logging import get_logger, log_event
from app.core.metrics import LLM_CALLS, LLM_TOKENS
from app.core.net import use_system_certificates
from app.observability.tracing import traceable

log = get_logger(__name__)


class LLMUnavailable(Exception):
    pass


class InvalidOutput(Exception):
    """The model answered, but not in the required format (move on to the next model)."""


@dataclass
class LLMResult:
    text: str
    model: str | None
    fallback_level: int
    mode: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: list[dict[str, Any]] = field(default_factory=list)


class _LRU:
    def __init__(self, size=512):
        self.size, self.d, self.lock = size, OrderedDict(), threading.Lock()

    def get(self, k):
        with self.lock:
            if k in self.d:
                self.d.move_to_end(k)
                return self.d[k]

    def put(self, k, v):
        with self.lock:
            self.d[k] = v
            self.d.move_to_end(k)
            if len(self.d) > self.size:
                self.d.popitem(last=False)


class CircuitBreaker:
    def __init__(self, failures: int, cooldown_s: int):
        self.threshold, self.cooldown, self.fails, self.open_until = failures, cooldown_s, 0, 0.0

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self.open_until

    def success(self):
        self.fails = 0

    def failure(self):
        self.fails += 1
        if self.fails >= self.threshold:
            self.open_until = time.monotonic() + self.cooldown
            log.warning(f"LLM circuit opened for {self.cooldown}s")


class OpenRouterClient:
    def __init__(self, s: Settings, transport=None):
        """`transport` lets tests inject a fake: callable(model_list, messages, **kw) -> dict."""
        self.s = s
        self.cache = _LRU()
        self.breaker = CircuitBreaker(s.llm_circuit_failures, s.llm_circuit_cooldown_s)
        self._client = None
        self._gateway = None
        self._transport = transport
        if transport is None and s.llm_enabled:
            use_system_certificates()
        if transport is None and s.llm_enabled and s.gateway_configured:
            import httpx

            self._gateway = httpx.Client(
                base_url=s.llm_gateway_url.rstrip("/"), timeout=s.llm_gateway_timeout_s,
                headers={"Authorization": f"Bearer {s.llm_gateway_api_key.get_secret_value().strip()}",
                         "Content-Type": "application/json"})
        if transport is None and s.llm_enabled and s.openrouter_configured:
            from openai import OpenAI

            self._client = OpenAI(
                base_url=s.openrouter_base_url,
                api_key=s.openrouter_api_key.get_secret_value(),
                timeout=s.llm_timeout_s,
                max_retries=0,  # retries handled here so we can log each attempt
                default_headers={"HTTP-Referer": "https://github.com/incident-kb-assistant",
                                 "X-Title": "Incident KB Assistant"},
            )

    @property
    def enabled(self) -> bool:
        return self._transport is not None or self._client is not None or self._gateway is not None

    @property
    def chain(self) -> list[str]:
        return self.s.llm_chain

    def status(self) -> dict:
        chain = self.chain
        return {"enabled": self.enabled, "mode": "llm" if self.enabled else "offline",
                "primary_model": chain[0], "fallback_models": chain[1:], "circuit_open": self.breaker.is_open,
                "gateway": {"configured": self.s.gateway_configured, "url": self.s.llm_gateway_url, "model": self.s.llm_gateway_model},
                "openrouter_configured": self.s.openrouter_configured}

    # ------------------------------------------------------------------ health check
    def probe(self, model: str, timeout_s: float = 40.0) -> dict:
        """Call ONE model directly (no cache, no routing, no fallback) with a tiny JSON task; report the outcome.
        Used by the admin "Test LLM chain" button and scripts/check_llm.py to show which models really answer."""
        if not self.enabled:
            return {"model": model, "ok": False, "error": "LLM disabled (no LLM_GATEWAY_API_KEY / OPENROUTER_API_KEY or LLM_MODE=offline)"}
        msgs = [{"role": "system", "content": "Reply with JSON only."},
                {"role": "user", "content": 'Classify this IT incident. Return {"category": "<one word>", "ok": true}. '
                                            "Incident: users cannot log in because the database is refusing connections."}]
        t = time.perf_counter()
        try:
            out = self._call([model], msgs, json_mode=True, max_tokens=120, deadline=time.perf_counter() + timeout_s)
            return {"model": model, "ok": True, "latency_ms": round((time.perf_counter() - t) * 1000),
                    "answered_by": out["model"], "sample": parse_json(out["text"]), "tokens": out["prompt_tokens"] + out["completion_tokens"]}
        except Exception as e:  # noqa: BLE001 - report every failure mode (401 key, 404 model, 429 rate limit, timeout, bad JSON)
            return {"model": model, "ok": False, "latency_ms": round((time.perf_counter() - t) * 1000),
                    "error": f"{e.__class__.__name__}: {str(e)[:180]}"}

    def check_chain(self) -> dict:
        """Probe every model of the fallback chain (and the validator) in parallel."""
        from concurrent.futures import ThreadPoolExecutor

        chain = self.chain
        roles = {m: ("primary" if i == 0 else f"fallback {i}") for i, m in enumerate(chain)}
        if self.s.openrouter_configured or not self.s.gateway_configured:
            # with a gateway key the judge asks the gateway first; the OpenRouter validator is only its backup
            roles.setdefault(self.s.llm_validator_model, "judge backup" if self.s.gateway_configured else "validator (LLM judge)")
        with ThreadPoolExecutor(max_workers=len(roles)) as ex:
            results = list(ex.map(self.probe, roles))
        for r in results:
            r["role"] = roles[r["model"]]
        working = [r["model"] for r in results if r["ok"] and r["role"] not in ("validator (LLM judge)", "judge backup")]
        errors = " ".join(r.get("error", "") for r in results)
        gateway_error = next((r.get("error", "") for r in results if r["model"] == self.s.gateway_model_id and not r["ok"]), "")
        hint = None
        if gateway_error and any(c in gateway_error for c in ("401", "403")):
            hint = ("The OpenAI gateway rejected the learner key - check LLM_GATEWAY_API_KEY in .env (validate it on the gateway page)."
                    + (" OpenRouter models answer meanwhile." if working else " Answers use the ML fallback meanwhile."))
        elif gateway_error and "429" in gateway_error:
            hint = "The OpenAI gateway is rate-limiting this learner key (429). " + (
                "OpenRouter models answer meanwhile." if working else "Answers use the ML fallback meanwhile.")
        elif not working and "free-models-per-day" in errors:
            hint = ("The OpenRouter key has used today's free-model quota (about 50 requests/day without credits, 1,000/day after "
                    "a one-time $10 top-up). It resets at 00:00 UTC. Until then answers come from the ML fallback.")
        elif not working and ("401" in errors or "No auth" in errors or "User not found" in errors):
            hint = "The OpenRouter key is invalid or revoked - create a new key and put it in .env (OPENROUTER_API_KEY)."
        elif not working and "404" in errors:
            hint = "A model name no longer exists on OpenRouter - check https://openrouter.ai/models?q=free and update .env."
        return {"enabled": self.enabled, "circuit_open": self.breaker.is_open, "models": results, "hint": hint,
                "working": len(working), "chain_length": len(chain),
                "verdict": ("LLM working" if working else "no LLM reachable - answers use the ML fallback (level 3)")
                if self.enabled else "LLM disabled - answers use the ML fallback (level 3)"}

    # ------------------------------------------------------------------ transport
    def _call(self, models: list[str], messages: list[dict], json_mode: bool, max_tokens: int, deadline: float | None = None) -> dict:
        out = self._send(models, messages, json_mode, max_tokens, deadline)
        if json_mode:  # quality gate: a model that returns unparseable JSON counts as a failure -> next model
            try:
                parse_json(out["text"])
            except ValueError as e:
                raise InvalidOutput(f"invalid JSON from {out['model']}: {e}") from e
        return out

    def _send(self, models: list[str], messages: list[dict], json_mode: bool, max_tokens: int, deadline: float | None = None) -> dict:
        if self._transport is not None:
            return self._transport(models, messages, json_mode=json_mode, max_tokens=max_tokens)
        if models[0].startswith("gateway:"):
            return self._send_gateway(messages, json_mode, max_tokens, deadline)
        if self._client is None:
            raise RuntimeError("OpenRouter not configured (no OPENROUTER_API_KEY)")
        models = [m for m in models if not m.startswith("gateway:")]
        # OpenRouter-native routing: try these models in order inside one request (max 3 per request).
        # `reasoning.exclude` keeps hidden chain-of-thought out of the reply (reasoning models otherwise
        # spend the token budget thinking and return truncated JSON).
        extra = {"reasoning": {"effort": "low", "exclude": True}}
        if len(models) > 1:
            extra["models"] = models[:3]
        # never let one request outlive the caller's time budget (in-flight calls can't be interrupted otherwise)
        timeout = self.s.llm_timeout_s if deadline is None else max(5.0, min(self.s.llm_timeout_s, deadline - time.perf_counter()))
        kwargs = dict(model=models[0], messages=messages, temperature=self.s.llm_temperature,
                      max_tokens=max_tokens, extra_body=extra, timeout=timeout)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            r = self._client.chat.completions.create(**kwargs)
        except Exception as e:
            # some models reject response_format - retry once without it
            if json_mode and "response_format" in str(e).lower():
                kwargs.pop("response_format")
                r = self._client.chat.completions.create(**kwargs)
            else:
                raise
        if not getattr(r, "choices", None) or not (r.choices[0].message.content or "").strip():
            raise RuntimeError("empty completion")
        u = r.usage
        return {"text": r.choices[0].message.content, "model": r.model or models[0],
                "prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
                "completion_tokens": getattr(u, "completion_tokens", 0) or 0}

    def _send_gateway(self, messages: list[dict], json_mode: bool, max_tokens: int, deadline: float | None = None) -> dict:
        """The course's OpenAI gateway: POST /v1/chat/completions with the learner key. The gateway chooses the model
        (gpt-4o-mini), takes response_format "json"|"text" and caps max_tokens at 500."""
        if self._gateway is None:
            raise RuntimeError("OpenAI gateway not configured (no LLM_GATEWAY_API_KEY)")
        timeout = self.s.llm_gateway_timeout_s if deadline is None else \
            max(5.0, min(self.s.llm_gateway_timeout_s, deadline - time.perf_counter()))
        body = {"messages": [{"role": m["role"], "content": str(m["content"])} for m in messages],
                "temperature": self.s.llm_temperature, "max_tokens": max(1, min(max_tokens, self.s.llm_gateway_max_tokens)),
                "response_format": "json" if json_mode else "text"}
        r = self._gateway.post("/v1/chat/completions", json=body, timeout=timeout)
        if r.status_code >= 400:
            detail = r.text[:200].replace(self.s.llm_gateway_api_key.get_secret_value(), "***")
            raise RuntimeError(f"Error code: {r.status_code} - {detail}")
        data = r.json()
        text, usage, model = _gateway_payload(data)
        if not (text or "").strip():
            raise RuntimeError("empty completion")
        return {"text": text, "model": f"gateway:{model or self.s.llm_gateway_model}",
                "prompt_tokens": int(usage.get("prompt_tokens") or 0), "completion_tokens": int(usage.get("completion_tokens") or 0)}

    def _with_retries(self, models, messages, json_mode, max_tokens, attempts, level, deadline: float) -> dict | None:
        for i in range(self.s.llm_max_retries + 1):
            if time.perf_counter() > deadline:
                attempts.append({"level": level, "models": models, "ok": False, "error": "skipped: LLM time budget exhausted"})
                return None
            t = time.perf_counter()
            try:
                out = self._call(models, messages, json_mode, max_tokens, deadline)
                attempts.append({"level": level, "models": models, "ok": True, "ms": round((time.perf_counter() - t) * 1000)})
                return out
            except Exception as e:
                msg = f"{e.__class__.__name__}: {str(e)[:200]}"
                attempts.append({"level": level, "models": models, "ok": False, "error": msg,
                                 "ms": round((time.perf_counter() - t) * 1000)})
                LLM_CALLS.labels(models[0], "error", str(level)).inc()
                # 429 "rate-limited upstream" on free models: don't wait on the same model, move to the next one
                retriable = not isinstance(e, InvalidOutput) and "429" not in msg and any(
                    x in msg.lower() for x in ("timeout", "timed out", "502", "503", "500", "connection", "empty"))
                if not retriable or i == self.s.llm_max_retries:
                    return None
                time.sleep(min(0.5 * 2 ** i, 4))
        return None

    # ------------------------------------------------------------------ public
    @traceable("llm", "openrouter_completion", process_outputs=lambda r: {
        "output": r.text[:4000], "model": r.model, "fallback_level": r.fallback_level, "mode": r.mode, "latency_ms": r.latency_ms,
        "usage_metadata": {"input_tokens": r.prompt_tokens, "output_tokens": r.completion_tokens,
                           "total_tokens": r.prompt_tokens + r.completion_tokens}})
    def complete(self, messages: list[dict], json_mode: bool = True, max_tokens: int | None = None,
                 models: list[str] | None = None, budget_s: float | None = None) -> LLMResult:
        """Raises LLMUnavailable if every LLM level failed (caller applies L3)."""
        t0 = time.perf_counter()
        messages = egress_filter(messages)  # no secrets / personal data / planted instructions leave the service
        chain = models or self.chain
        max_tokens = max_tokens or self.s.llm_max_tokens
        key = hashlib.sha256(json.dumps([chain, messages, json_mode], sort_keys=True).encode()).hexdigest()
        if (hit := self.cache.get(key)) is not None:
            return LLMResult(hit["text"], hit["model"], 0, "cache", round((time.perf_counter() - t0) * 1000, 1))
        if not self.enabled:
            raise LLMUnavailable("LLM disabled (no LLM_GATEWAY_API_KEY / OPENROUTER_API_KEY or LLM_MODE=offline)")
        if self.breaker.is_open:
            raise LLMUnavailable("LLM circuit breaker open")

        attempts: list[dict] = []
        deadline = t0 + (budget_s or self.s.llm_total_budget_s)
        # L1: the gateway alone (it serves one model), or OpenRouter with native routing over the chain
        first = chain[:1] if chain[0].startswith("gateway:") else chain
        out = self._with_retries(first, messages, json_mode, max_tokens, attempts, level=1, deadline=deadline)
        level = 1
        if out is None:  # L2: app-side chain, one model at a time (skip primary - already failed)
            level = 2
            for m in chain[1:]:
                out = self._with_retries([m], messages, json_mode, max_tokens, attempts, level=2, deadline=deadline)
                if out:
                    break
        if out is None:
            self.breaker.failure()
            log_event(log, "llm_all_levels_failed", attempts=attempts)
            e = LLMUnavailable("All LLM models failed")
            e.attempts = attempts
            raise e

        self.breaker.success()
        # note: at level 1 OpenRouter may itself have routed to a fallback model; `model` reports which one
        LLM_CALLS.labels(out["model"], "ok", str(level)).inc()
        LLM_TOKENS.labels(out["model"], "prompt").inc(out["prompt_tokens"])
        LLM_TOKENS.labels(out["model"], "completion").inc(out["completion_tokens"])
        self.cache.put(key, {"text": out["text"], "model": out["model"]})
        res = LLMResult(out["text"], out["model"], level, "llm", round((time.perf_counter() - t0) * 1000, 1),
                        out["prompt_tokens"], out["completion_tokens"], attempts)
        log_event(log, "llm_call", model=res.model, level=level, ms=res.latency_ms,
                  prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens)
        return res


def _gateway_payload(data: Any) -> tuple[str, dict, str | None]:
    """Text, usage and model from a gateway reply: an OpenAI-style completion, or a flat {content|response|output} body."""
    if isinstance(data, str):
        return data, {}, None
    usage = data.get("usage") or {}
    if data.get("choices"):
        msg = data["choices"][0].get("message") or {}
        return msg.get("content") or data["choices"][0].get("text") or "", usage, data.get("model")
    for k in ("content", "response", "output", "text", "message", "result"):
        v = data.get(k)
        if isinstance(v, dict):
            v = v.get("content")
        if isinstance(v, str):
            return v, usage, data.get("model")
    return "", usage, data.get("model")


def parse_json(text: str) -> dict:
    """Tolerant JSON extraction: strips ```json fences, leading prose and <think> blocks, and repairs the
    two most common model mistakes (trailing commas, unclosed brackets from a truncated reply)."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1]
        t = t[4:] if t.lower().startswith("json") else t
    start = t.find("{")
    if start == -1:
        raise ValueError("no JSON object in LLM output")
    end = t.rfind("}")
    candidate = t[start:end + 1] if end > start else t[start:]
    for attempt in (candidate, _repair(candidate), _repair(t[start:])):
        try:
            out = json.loads(attempt)
            if isinstance(out, dict):
                return out
        except json.JSONDecodeError:
            continue
    raise ValueError("unparseable JSON in LLM output")


_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')  # a complete JSON string literal


def _repair(s: str) -> str:
    s = re.sub(r",\s*([}\]])", r"\1", s)               # trailing commas
    no_strings = _STRING.sub("", s)
    if no_strings.count('"') % 2:                       # reply cut inside a string -> close it
        s += '"'
        no_strings = _STRING.sub("", s)
    s = re.sub(r",\s*$", "", s.rstrip())
    opens = []
    for ch in no_strings:                               # brackets outside string literals only
        if ch in "{[":
            opens.append(ch)
        elif ch in "}]" and opens:
            opens.pop()
    return s + "".join("}" if o == "{" else "]" for o in reversed(opens))
