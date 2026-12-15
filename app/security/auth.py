"""M8 Authentication & Authorization (Bearer/API-Key/Session Cookie + RBAC Roles)."""
from enum import Enum
import hashlib
import hmac
import secrets
import time
from typing import Callable, Dict, List, Optional
from fastapi import Cookie, Header, HTTPException, status
from pydantic import BaseModel

from app.config import AppSettings

SESSION_COOKIE_NAME = "par_session"
SESSION_TTL_SEC = 7 * 24 * 3600  # 7 days
_MAX_LOGIN_FAILS = 5
_RATE_WINDOW_SEC = 60.0
_failed_attempts: Dict[str, List[float]] = {}


class Role(str, Enum):
    """Authorization roles for API access control."""

    READER = "reader"
    ADMIN = "admin"


class AuthContext(BaseModel):
    """Resolved authentication and authorization context for a request."""

    authenticated: bool
    role: Role
    subject: str


def _extract_token(
    authorization: Optional[str],
    x_api_key: Optional[str],
) -> Optional[str]:
    if authorization:
        parts = authorization.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
    if x_api_key:
        return x_api_key.strip()
    return None


def _session_signing_key(cfg: AppSettings) -> Optional[bytes]:
    if not cfg.api_auth_token and not cfg.api_readonly_token:
        return None
    seed = f"{cfg.api_auth_token or ''}:{cfg.api_readonly_token or ''}".encode("utf-8")
    return hmac.new(seed, b"par-session-v1", hashlib.sha256).digest()


def sign_session_cookie(
    role: Role,
    settings: Optional[AppSettings] = None,
    ttl_sec: int = SESSION_TTL_SEC,
) -> str:
    """Create an HMAC-SHA256 signed session cookie value for the given role."""
    cfg = settings or AppSettings.from_env()
    key = _session_signing_key(cfg)
    if not key:
        raise ValueError("Cannot sign session cookie without configured API tokens")
    exp = int(time.time()) + max(1, ttl_sec)
    payload = f"{role.value}.{exp}"
    sig = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def verify_session_cookie(
    cookie_value: Optional[str],
    settings: Optional[AppSettings] = None,
) -> Optional[AuthContext]:
    """Verify a signed session cookie; return AuthContext or None if invalid/expired."""
    if not cookie_value:
        return None
    parts = cookie_value.split(".")
    if len(parts) != 3:
        return None
    role_str, exp_str, sig = parts
    try:
        role = Role(role_str)
        exp = int(exp_str)
    except (ValueError, TypeError):
        return None
    if exp <= int(time.time()):
        return None

    cfg = settings or AppSettings.from_env()
    if role == Role.ADMIN and not cfg.api_auth_token:
        return None
    if role == Role.READER and not cfg.api_readonly_token:
        return None

    key = _session_signing_key(cfg)
    if not key:
        return None
    payload = f"{role.value}.{exp}"
    expected_sig = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not secrets.compare_digest(sig, expected_sig):
        return None
    return AuthContext(
        authenticated=True,
        role=role,
        subject=f"{role.value}-session",
    )


def check_login_rate_limit(client_ip: str) -> None:
    """Raise 429 if client_ip exceeded failed login attempts within the window."""
    now = time.monotonic()
    recent = [t for t in _failed_attempts.get(client_ip, []) if now - t < _RATE_WINDOW_SEC]
    if recent:
        _failed_attempts[client_ip] = recent
    else:
        _failed_attempts.pop(client_ip, None)
    if len(recent) >= _MAX_LOGIN_FAILS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Try again in 1 minute.",
        )


def record_login_failure(client_ip: str) -> None:
    """Record a failed login timestamp for rate limiting."""
    now = time.monotonic()
    recent = [t for t in _failed_attempts.get(client_ip, []) if now - t < _RATE_WINDOW_SEC]
    recent.append(now)
    _failed_attempts[client_ip] = recent


def clear_login_failures(client_ip: str) -> None:
    """Clear failed login history after a successful login."""
    _failed_attempts.pop(client_ip, None)


def reset_login_rate_limit() -> None:
    """Reset all in-memory login rate-limit state (for tests)."""
    _failed_attempts.clear()


def authenticate_token(
    token: Optional[str],
    settings: Optional[AppSettings] = None,
) -> AuthContext:
    """Validate a token against configured admin/readonly tokens."""
    cfg = settings or AppSettings.from_env()
    admin_token = cfg.api_auth_token
    readonly_token = cfg.api_readonly_token

    # Open local dev mode when no tokens are configured
    if not admin_token and not readonly_token:
        return AuthContext(authenticated=False, role=Role.ADMIN, subject="local-dev")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if admin_token and secrets.compare_digest(token, admin_token):
        return AuthContext(authenticated=True, role=Role.ADMIN, subject="admin-token")

    if readonly_token and secrets.compare_digest(token, readonly_token):
        return AuthContext(
            authenticated=True, role=Role.READER, subject="readonly-token"
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid API token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def resolve_auth_context(
    authorization: Optional[str] = None,
    x_api_key: Optional[str] = None,
    session_cookie: Optional[str] = None,
    settings: Optional[AppSettings] = None,
) -> AuthContext:
    """Resolve auth from Bearer/X-API-Key header first, then signed session cookie."""
    token = _extract_token(authorization, x_api_key)
    if token:
        return authenticate_token(token, settings=settings)
    cookie_ctx = verify_session_cookie(session_cookie, settings=settings)
    if cookie_ctx is not None:
        return cookie_ctx
    return authenticate_token(None, settings=settings)


def require_auth(required_role: Role = Role.READER) -> Callable[..., AuthContext]:
    """FastAPI dependency enforcing authentication and minimum role."""

    async def _dependency(
        authorization: Optional[str] = Header(default=None),
        x_api_key: Optional[str] = Header(default=None),
        par_session: Optional[str] = Cookie(default=None),
    ) -> AuthContext:
        ctx = resolve_auth_context(
            authorization=authorization,
            x_api_key=x_api_key,
            session_cookie=par_session,
        )
        if required_role == Role.ADMIN and ctx.role != Role.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin role required for this operation",
            )
        return ctx

    return _dependency
