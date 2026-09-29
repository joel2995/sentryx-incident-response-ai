"""Layered guardrails for an assistant that reads user text, retrieves KB documents and calls third-party LLMs.

  1. INPUT    screen_input()      normalise (NFKC, strip invisible/control chars) -> length -> prompt-injection
                                  -> mask secrets and personal data. Blocked input never reaches retrieval or an LLM.
  2. CONTEXT  sanitize_context()  neutralise instruction-like text inside retrieved KB documents (indirect injection).
  3. EGRESS   egress_filter()     last line of defence in the LLM client: nothing sent to OpenRouter carries secrets/PII.
  4. OUTPUT   screen_output()     mask secrets/PII in the answer; steps with destructive or security-weakening actions
                                  are marked REVIEW REQUIRED and force escalation (human approval before execution).
  Plus: grounding / citation checks (services/quality.py), calibrated out-of-scope refusal (retrieval/hybrid.py),
  auth + roles, rate limiting and login throttling (core/security.py, workspace/auth.py).
Every trigger is counted in STATS (shown on the admin System page).
"""
import re
import threading
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field

from app.core.security import detect_prompt_injection, redact_pii

# ---------------------------------------------------------------- secrets (engineers paste logs and configs)
SECRET_PATTERNS: dict[str, tuple[re.Pattern, str]] = {
    "PRIVATE_KEY": (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), "<PRIVATE_KEY>"),
    "AWS_KEY": (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "<AWS_KEY>"),
    "GITHUB_TOKEN": (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), "<GITHUB_TOKEN>"),
    "API_KEY": (re.compile(r"\bsk-(?:or-v1-|proj-|ant-)?[A-Za-z0-9_-]{20,}"), "<API_KEY>"),
    "SLACK_TOKEN": (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "<SLACK_TOKEN>"),
    "JWT": (re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"), "<JWT>"),
    "URL_CREDENTIALS": (re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^\s:/@]+:[^\s@/]+@", re.I), r"\1<CREDENTIALS>@"),
    "PASSWORD": (re.compile(r"\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|client[_-]?secret)"
                            r"(\s*[:=]\s*)(?!<)(\"[^\"]*\"|'[^']*'|\S+)", re.I), r"\1\2<REDACTED>"),
}


def redact_secrets(text: str) -> tuple[str, list[str]]:
    found = []
    for label, (pat, repl) in SECRET_PATTERNS.items():
        if pat.search(text):
            found.append(label)
            text = pat.sub(repl, text)
    return text, found


def mask_sensitive(text: str) -> tuple[str, list[str]]:
    """Secrets first (their patterns are more specific), then personal data."""
    text, secrets = redact_secrets(text or "")
    text, pii = redact_pii(text)
    return text, secrets + pii


# ---------------------------------------------------------------- unsafe remediation actions
UNSAFE_ACTIONS = {
    r"\bdrop (table|database|schema)\b|\btruncate table\b|\bdelete from \w+\s*;?\s*$": "destructive database command",
    r"\brm -rf\b|\bdel /[sq]\b|\bformat [a-z]:|\bmkfs\b|\bdd if=": "destructive file-system command",
    r"disabl\w* (the )?(firewall|mfa|2fa|antivirus|edr|ssl|tls|authentication|audit)": "disables a security control",
    r"chmod (-r )?777|grant all privileges|--privileged\b": "over-broad permissions",
    r"verify\s*=\s*false|--insecure\b|-k https?://": "skips certificate verification",
}
_unsafe = [(re.compile(p, re.I | re.M), label) for p, label in UNSAFE_ACTIONS.items()]


def unsafe_flags(text: str) -> list[str]:
    return sorted({label for pat, label in _unsafe if pat.search(text or "")})


# ---------------------------------------------------------------- normalisation + counters
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize(text: str) -> str:
    """NFKC folds look-alike characters (full-width letters, ligatures) so filters can't be dodged with them."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _CONTROL.sub(" ", _INVISIBLE.sub("", text))
    return re.sub(r"[ \t]+", " ", text).strip()


class _Stats:
    def __init__(self):
        self.c, self.lock = Counter(), threading.Lock()

    def hit(self, *keys: str):
        with self.lock:
            self.c.update(keys)

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return dict(self.c)


STATS = _Stats()


# ---------------------------------------------------------------- 1. input
@dataclass
class InputReport:
    text: str                      # normalised and masked: the only version used downstream
    blocked: bool = False
    reason: str | None = None
    masked: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=lambda: ["normalize", "length", "prompt_injection", "secrets", "pii"])

    def as_dict(self) -> dict:
        return asdict(self)


def screen_input(text: str, max_chars: int = 2000) -> InputReport:
    STATS.hit("input_screened")
    clean = normalize(text)
    if not clean:
        STATS.hit("blocked_empty")
        return InputReport("", True, "Empty query.")
    if len(clean) > max_chars:
        STATS.hit("blocked_too_long")
        _event("guardrail.blocked", {"check": "length", "chars": len(clean)})
        return InputReport(clean[:max_chars], True, f"Query longer than {max_chars} characters.")
    if detect_prompt_injection(clean):
        STATS.hit("blocked_prompt_injection")
        _event("guardrail.blocked", {"check": "prompt_injection", "chars": len(clean)})  # the text itself is not shipped
        return InputReport(clean, True, "Query looks like a prompt-injection attempt; refused.")
    masked, found = mask_sensitive(clean)
    if found:
        STATS.hit("input_masked", *(f"masked_{t.lower()}" for t in found))
        _event("guardrail.masked", {"stage": "input", "types": found})
    return InputReport(masked, masked=found)


def _event(event_type: str, data: dict) -> None:
    from app.events.bus import publish  # local import: the bus is optional for this module
    publish(event_type, data)


def mask_warning(found: list[str]) -> str:
    return (f"Sensitive data was masked before processing ({', '.join(found)}). "
            "Never paste passwords, keys or personal data into tickets.")


# ---------------------------------------------------------------- 2. context (indirect injection)
def sanitize_context(text: str) -> str:
    """KB articles are written by people; an instruction planted in one must not steer the LLM."""
    out = []
    for line in str(text).split("\n"):
        if detect_prompt_injection(normalize(line)):
            STATS.hit("context_neutralized")
            line = "[instruction-like text removed by guardrail]"
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------- 3. egress
def egress_filter(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            content, found = mask_sensitive(sanitize_context(m["content"]))
            if found:
                STATS.hit("egress_masked")
            m = {**m, "content": content}
        out.append(m)
    return out


# ---------------------------------------------------------------- 4. output
REVIEW_TAG = "[REVIEW REQUIRED] "


def screen_output(sug) -> dict:
    """Mutates a ResolutionSuggestion in place. Returns what the output guardrail did."""
    masked: set[str] = set()

    def clean(s):
        if not s:
            return s
        s2, found = mask_sensitive(s)
        masked.update(found)
        return s2

    sug.summary = clean(sug.summary)
    sug.workaround = clean(sug.workaround)
    flagged = []
    for i, st in enumerate(sug.steps, 1):
        st.action = clean(st.action)
        if (flags := unsafe_flags(st.action)) and not st.action.startswith(REVIEW_TAG):
            st.action = REVIEW_TAG + st.action
            flagged.append({"step": i, "flags": flags})
    if flagged:
        STATS.hit("output_unsafe_steps")
        _event("guardrail.review_required", {"stage": "output", "unsafe_steps": flagged})
        labels = sorted({f for x in flagged for f in x["flags"]})
        sug.escalate = True
        reason = f"Guardrail: risky action(s) ({', '.join(labels)}) need L2 review / change approval before execution"
        sug.escalation_reason = f"{sug.escalation_reason}; {reason}" if sug.escalation_reason else reason
    if masked:
        STATS.hit("output_masked")
    return {"unsafe_steps": flagged, "masked": sorted(masked)}
