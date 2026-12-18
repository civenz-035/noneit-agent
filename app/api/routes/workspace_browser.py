"""Built-in workspace browser: strictly local-only proxy for loopback dev servers.

The Browser tab loads same-origin and proxied localhost pages inside the
workspace. Cross-origin loopback pages cannot be inspected from the parent
document unless they are served from the app origin, so this route fetches
them server-side and returns the response with an injected ``<base>`` tag.

Security rules:
- only ``http``/``https`` URLs whose hostname is a literal loopback name
  (``127.0.0.1``, ``localhost``, ``::1``);
- no credentials in the URL;
- only ports that belong to a running workspace server (or the app itself);
- redirects are re-validated before following, capped at 3 hops;
- authorization and cookie headers are never forwarded.
"""
import html
import re
from pathlib import Path
from typing import Set
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.api.routes import workspace_preview
from app.config import get_settings
from app.security import AuthContext, Role, require_auth

router = APIRouter()

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}
BLOCKED_PORTS = {4098}  # internal model proxy with unauthenticated /shutdown
MAX_BYTES = 8 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_SEC = 15.0
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_CSP_META = re.compile(
    r"<meta[^>]+http-equiv=[\"']?content-security-policy[\"']?[^>]*>", re.IGNORECASE
)
_HEAD_OPEN = re.compile(r"<head\b[^>]*>", re.IGNORECASE)


def _authorized_ports(root_str: str, root: Path) -> Set[int]:
    ports: Set[int] = set()
    entry = workspace_preview._registry_entry(root_str)
    if entry:
        ports.add(int(entry["port"]))
    detected = workspace_preview._detect_running_server(root_str, root)
    if detected:
        ports.add(int(detected["port"]))
    app_port = int(getattr(get_settings(), "app_port", 0) or 0)
    if app_port:
        ports.add(app_port)
    return ports - BLOCKED_PORTS


def validate_target(url: str, root_str: str, root: Path) -> str:
    raw = (url or "").strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid URL")
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Only http and https URLs are allowed")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Credentials in URLs are not allowed")
    host = (parsed.hostname or "").lower().rstrip(".")
    if host in BLOCKED_HOSTS or host not in LOOPBACK_HOSTS:
        raise HTTPException(status_code=403, detail="Only localhost targets are allowed")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port in BLOCKED_PORTS or port not in _authorized_ports(root_str, root):
        raise HTTPException(status_code=403, detail="Port is not an authorized workspace server")
    try:
        normalized = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid URL")
    return normalized


def inject_base(document: str, target: str) -> str:
    cleaned = _CSP_META.sub("", document)
    base = f'<base href="{html.escape(target, quote=True)}">'
    match = _HEAD_OPEN.search(cleaned)
    if match:
        return cleaned[: match.end()] + base + cleaned[match.end():]
    return base + cleaned


@router.get("/agent/workspace/browser/proxy")
async def browser_proxy(
    url: str = Query(..., min_length=1, max_length=4096),
    _auth: AuthContext = Depends(require_auth(Role.READER)),
) -> Response:
    settings = get_settings()
    root = settings.workspace_root.resolve()
    root_str = str(root)
    current = validate_target(url, root_str, root)

    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=TIMEOUT_SEC) as client:
            for _ in range(MAX_REDIRECTS + 1):
                async with client.stream(
                    "GET",
                    current,
                    headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
                ) as upstream:
                    location = upstream.headers.get("location")
                    if upstream.status_code in REDIRECT_STATUSES and location:
                        current = validate_target(urljoin(current, location), root_str, root)
                        continue

                    chunks = []
                    total = 0
                    async for chunk in upstream.aiter_bytes():
                        total += len(chunk)
                        if total > MAX_BYTES:
                            raise HTTPException(status_code=502, detail="Response too large")
                        chunks.append(chunk)

                    body = b"".join(chunks)
                    content_type = upstream.headers.get("content-type", "application/octet-stream")
                    media_type = content_type.split(";")[0].strip().lower()
                    if media_type in ("text/html", "application/xhtml+xml"):
                        encoding = upstream.encoding or "utf-8"
                        text = inject_base(body.decode(encoding, errors="replace"), current)
                        body = text.encode("utf-8")
                        content_type = "text/html; charset=utf-8"
                    return Response(
                        content=body,
                        status_code=upstream.status_code,
                        media_type=content_type,
                        headers={"Cache-Control": "no-store", "X-Par-Proxy-Target": current},
                    )
            raise HTTPException(status_code=502, detail="Too many redirects")
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Local server did not respond: {exc}")
