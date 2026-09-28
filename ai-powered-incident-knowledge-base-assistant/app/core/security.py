"""Service auth, rate limiting, input guardrails and PII redaction."""
import re
import secrets
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader

from app.core.config import get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Depends(api_key_header)) -> str:
    expected = get_settings().service_api_key.get_secret_value()
    if not key or not secrets.compare_digest(key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing X-API-Key")
    return key


class RateLimiter:
    """Sliding-window limiter per client (API key or IP). In-memory: fine for a single instance."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        limit = get_settings().rate_limit_per_minute
        client = request.headers.get("X-API-Key") or (request.client.host if request.client else "anon")
        now, window = time.monotonic(), self.hits[client]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Rate limit {limit}/minute exceeded")
        window.append(now)


rate_limiter = RateLimiter()

# ---------------------------------------------------------------- guardrails
INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts?)",
    r"(reveal|print|show|repeat).{0,30}(system prompt|hidden instructions|api key)",
    r"you are now (?!an? (sre|engineer))",
    r"disregard (the )?(rules|instructions)",
    r"jailbreak|DAN mode",
]
_inj = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def detect_prompt_injection(text: str) -> bool:
    return bool(_inj.search(text or ""))


PII_PATTERNS = {
    "EMAIL": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "PHONE": re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s-]?)?(?:\d[\s-]?){10}(?!\d)"),
    "IPV4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "AADHAAR": re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"),
}


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Replace PII with typed placeholders. Returns (clean_text, found_types)."""
    found = []
    for label, pat in PII_PATTERNS.items():
        if pat.search(text):
            found.append(label)
            text = pat.sub(f"<{label}>", text)
    return text, found


def validate_query(text: str) -> str:
    s = get_settings()
    text = (text or "").strip()
    if not text:
        raise HTTPException(422, "Query must not be empty")
    if len(text) > s.max_query_chars:
        raise HTTPException(422, f"Query longer than {s.max_query_chars} characters")
    return text
