"""The course OpenAI gateway as fallback level 1 (mocked HTTP - never calls the real gateway)."""
import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.llm.openrouter_client import LLMUnavailable, OpenRouterClient

KEY = "learner-test-key"


def _settings(gateway=KEY, openrouter=""):
    return get_settings().model_copy(update={"llm_mode": "auto", "llm_gateway_api_key": SecretStr(gateway),
                                             "openrouter_api_key": SecretStr(openrouter), "llm_max_retries": 1})


def _client(handler, **kw):
    llm = OpenRouterClient(_settings(**kw))
    llm._gateway = httpx.Client(base_url="https://gateway.test", transport=httpx.MockTransport(handler),
                                headers={"Authorization": f"Bearer {KEY}"})
    return llm


def test_chain_puts_gateway_first_and_keeps_openrouter_behind_it():
    assert _settings().llm_chain == ["gateway:gpt-4o-mini"]
    both = _settings(openrouter="or-key")
    assert both.llm_chain[0] == "gateway:gpt-4o-mini" and both.llm_chain[1] == both.llm_primary_model
    assert both.validator_chain[:2] == ["gateway:gpt-4o-mini", both.llm_validator_model]
    none = _settings(gateway="")
    assert none.llm_chain[0] == none.llm_primary_model and not none.llm_enabled


def test_gateway_request_shape_and_level1_answer():
    seen = {}

    def handler(req: httpx.Request):
        seen["path"], seen["auth"], seen["body"] = req.url.path, req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json={"id": "x", "model": "gpt-4o-mini", "choices": [{"message": {"role": "assistant",
                              "content": '{"ok": true}'}}], "usage": {"prompt_tokens": 12, "completion_tokens": 4}})

    r = _client(handler).complete([{"role": "user", "content": "Return JSON"}], max_tokens=1600)
    assert r.fallback_level == 1 and r.mode == "llm" and r.model == "gateway:gpt-4o-mini" and r.prompt_tokens == 12
    b = seen["body"]
    assert seen["path"] == "/v1/chat/completions" and seen["auth"] == f"Bearer {KEY}"
    assert b["response_format"] == "json" and b["max_tokens"] == 500 and "model" not in b      # gateway contract


def test_gateway_flat_reply_is_understood():
    r = _client(lambda req: httpx.Response(200, json={"content": '{"a": 1}'})).complete([{"role": "user", "content": "json"}])
    assert r.text == '{"a": 1}' and r.model == "gateway:gpt-4o-mini"


def test_gateway_failure_raises_for_ml_fallback_without_leaking_the_key():
    llm = _client(lambda req: httpx.Response(401, json={"detail": f"invalid key {KEY}"}))
    with pytest.raises(LLMUnavailable) as e:
        llm.complete([{"role": "user", "content": "json"}])
    errors = " ".join(a.get("error", "") for a in e.value.attempts)
    assert "401" in errors and KEY not in errors
    res = llm.check_chain()
    assert res["working"] == 0 and "learner key" in res["hint"]
