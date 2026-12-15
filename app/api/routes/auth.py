"""Authentication endpoints for Web UI cookie login/logout/status."""
from typing import Optional
from fastapi import APIRouter, Cookie, Header, HTTPException, Request, Response
from pydantic import BaseModel

from app.config import AppSettings
from app.security.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SEC,
    authenticate_token,
    check_login_rate_limit,
    clear_login_failures,
    record_login_failure,
    resolve_auth_context,
    sign_session_cookie,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    token: str = ""


@router.get("/status")
async def auth_status(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
    par_session: Optional[str] = Cookie(default=None),
) -> dict:
    """Return whether auth is enabled and if the current caller is authenticated."""
    cfg = AppSettings.from_env()
    auth_required = bool(cfg.api_auth_token or cfg.api_readonly_token)
    if not auth_required:
        return {
            "auth_required": False,
            "authenticated": True,
            "role": "admin",
            "subject": "local-dev",
        }
    try:
        ctx = resolve_auth_context(
            authorization=authorization,
            x_api_key=x_api_key,
            session_cookie=par_session,
            settings=cfg,
        )
        return {
            "auth_required": True,
            "authenticated": ctx.authenticated,
            "role": ctx.role.value,
            "subject": ctx.subject,
        }
    except HTTPException:
        return {
            "auth_required": True,
            "authenticated": False,
            "role": None,
            "subject": None,
        }


@router.post("/login")
async def auth_login(body: LoginRequest, request: Request, response: Response) -> dict:
    """Validate token and set an HttpOnly signed session cookie."""
    client_ip = request.client.host if request.client else "unknown"
    check_login_rate_limit(client_ip)

    cfg = AppSettings.from_env()
    try:
        ctx = authenticate_token(body.token.strip(), settings=cfg)
    except HTTPException:
        record_login_failure(client_ip)
        raise

    clear_login_failures(client_ip)
    if ctx.authenticated:
        cookie_val = sign_session_cookie(ctx.role, settings=cfg)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=cookie_val,
            max_age=SESSION_TTL_SEC,
            httponly=True,
            samesite="lax",
            secure=(request.url.scheme == "https"),
            path="/",
        )
    return {
        "ok": True,
        "role": ctx.role.value,
        "subject": ctx.subject,
    }


@router.post("/logout")
async def auth_logout(response: Response) -> dict:
    """Clear the session cookie."""
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}
