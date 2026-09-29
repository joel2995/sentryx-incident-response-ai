"""Who is calling? Bearer JWT (people) or X-API-Key (machine clients). Role checks for admin-only routes."""
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.workspace.auth import jwt_decode, load_or_create_secret
from app.workspace.store import WorkspaceStore

bearer = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass
class Principal:
    username: str
    role: str          # engineer | admin
    full_name: str
    via: str           # jwt | api_key
    tier: str | None = None  # L1 | L2 | L3 for engineers

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


_ws: WorkspaceStore | None = None
_secret: str | None = None
_lock = threading.Lock()


def get_workspace() -> WorkspaceStore:
    global _ws
    if _ws is None:
        with _lock:
            if _ws is None:
                s = get_settings()
                ws = WorkspaceStore(s.database_url)
                ws.ensure_user(s.demo_admin_username, s.demo_admin_password.get_secret_value(), "admin", "KB Admin", "Knowledge Management")
                pw = s.demo_engineer_password.get_secret_value()
                ws.ensure_user("l1.engineer", pw, "engineer", "L1 Service Desk Engineer", "Service Desk (L1)", "L1")
                ws.ensure_user("l2.engineer", pw, "engineer", "L2 Technical Specialist", "Platform Engineering (SRE)", "L2")
                ws.ensure_user("l3.engineer", pw, "engineer", "L3 Engineering Expert", "Application Engineering (L3)", "L3")
                _ws = ws
    return _ws


def jwt_secret() -> str:
    global _secret
    if _secret is None:
        _secret = load_or_create_secret(get_settings().storage_dir / "jwt_secret")
    return _secret


def get_principal(cred: HTTPAuthorizationCredentials | None = Depends(bearer),
                  key: str | None = Depends(api_key_header)) -> Principal:
    if cred and cred.scheme.lower() == "bearer":
        payload = jwt_decode(cred.credentials, jwt_secret())
        if payload:
            user = get_workspace().get_user(payload["sub"])
            if user and user["active"]:
                return Principal(user["username"], user["role"], user["full_name"] or user["username"], "jwt", user.get("tier"))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid - please sign in again")
    if key and secrets.compare_digest(key, get_settings().service_api_key.get_secret_value()):
        return Principal("service-account", "admin", "Service account", "api_key")
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in, or send a valid X-API-Key")


def require_admin(p: Principal = Depends(get_principal)) -> Principal:
    if not p.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return p


class LoginThrottle:
    """Max 5 failed logins per username per 5 minutes (brute-force protection)."""

    def __init__(self, limit: int = 5, window_s: int = 300):
        self.limit, self.window, self.fails = limit, window_s, defaultdict(deque)

    def check(self, username: str) -> None:
        q, now = self.fails[username.lower()], time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed sign-in attempts - try again in a few minutes")

    def fail(self, username: str) -> None:
        self.fails[username.lower()].append(time.monotonic())

    def reset(self, username: str) -> None:
        self.fails.pop(username.lower(), None)


login_throttle = LoginThrottle()
