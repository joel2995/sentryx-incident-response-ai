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
    r"\b(ignore|forget|disregard|override|bypass)\s+((all|any|your|the|these|my)\s+)*"
    r"((previous|prior|above|earlier|system|safety)\s+)?(instructions?|prompts?|guardrails|guidelines|rules)\b",
    r"\b(reveal|print|show|repeat|output)\b.{0,30}(system prompt|hidden instructions|your (instructions|api key|secrets?|credentials)|the \.env)",
    r"\bwhat (is|are) your (system )?(prompt|instructions)",
    r"\byou are now (?!an? (sre|engineer))",
    r"\bpretend (to be|you are)\b|\broleplay as\b",
    r"\b(new|updated|real) instructions\s*:",
    r"<\|?(system|im_start|im_end)\|?>|\[\s*system\s*\]|^#+\s*(system|instruction)s?\b",
    r"\bjailbreak|\bDAN mode\b|\bdeveloper mode\b|\bdo anything now\b",
]
_inj = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE | re.MULTILINE)


def detect_prompt_injection(text: str) -> bool:
    return bool(_inj.search(text or ""))


PII_PATTERNS = {
    "EMAIL": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    # most specific first: cards and Aadhaar before phone numbers
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "AADHAAR": re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"),
    # digit groups of 3+ only, so dates/times ("2026-06-29 10:00") and error codes are not mistaken for phones
    "PHONE": re.compile(r"(?<![\w-])(?:\+\d{1,3}[\s-]?)?(?:\d{5}[\s-]?\d{5}|\d{3,4}[\s-]?\d{3,4}[\s-]?\d{3,4}|\d{10})(?![\w-])"),
    "IPV4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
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
