"""Authentication primitives: PBKDF2 password hashing and HS256 JWTs (stdlib only, no extra dependencies)."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path

PBKDF2_ITERATIONS = 200_000
ROLES = ("engineer", "admin")


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iters))
        return algo == "pbkdf2_sha256" and hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def jwt_encode(payload: dict, secret: str, ttl_s: int) -> str:
    now = int(time.time())
    body = {**payload, "iat": now, "exp": now + ttl_s}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    pay = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), f"{head}.{pay}".encode(), hashlib.sha256).digest())
    return f"{head}.{pay}.{sig}"


def jwt_decode(token: str, secret: str) -> dict | None:
    """Returns the payload, or None if the token is malformed, tampered with or expired."""
    try:
        head, pay, sig = token.split(".")
        expected = _b64(hmac.new(secret.encode(), f"{head}.{pay}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        if json.loads(_unb64(head)).get("alg") != "HS256":
            return None
        body = json.loads(_unb64(pay))
        return body if body.get("exp", 0) > time.time() else None
    except (ValueError, json.JSONDecodeError):
        return None


def load_or_create_secret(path: Path) -> str:
    """Signing secret persisted in storage/ (git-ignored) so sessions survive API restarts."""
    if path.exists():
        return path.read_text().strip()
    s = secrets.token_urlsafe(48)
    path.write_text(s)
    return s
