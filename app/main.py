from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import (
    agent,
    agent_tasks,
    agent_tools,
    auth,
    channels,
    chat,
    commands,
    custom_commands,
    health,
    scheduler,
    settings as settings_routes,
    settings_agent,
    settings_providers,
    shared_events,
    shared_sessions,
    attachments,
    preview_file,
    ui_proposals,
    updates as updates_routes,
    vault,
    voice,
    workspace,
    workspace_attach,
    workspace_browser,
    workspace_nodes,
    workspace_nodes_admin,
    workspace_ops,
    workspace_preview,
    workspace_preview_fix,
    workspace_preview_projects,
    workspace_search,
    workspace_terminal,
    whatsapp,
)
from app.channels import ChannelPolicyStore
from app.commands import CommandRegistry
from app.config import get_settings, validate_settings
from app.core.lifecycle import get_run_manager
from app.core.session_coordinator import get_session_coordinator
from app.core.prompt_files import get_prompt_files
from app.scheduler import get_scheduler_runner
from app.workspace import close_shared_ssh_pool

settings = get_settings()
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MOBILE_DIR = Path(__file__).resolve().parent.parent / "mobile" / "dist"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate runtime configuration on startup and drain active runs on shutdown."""
    validate_settings(get_settings())
    get_prompt_files().ensure_defaults()
    CommandRegistry().ensure_defaults()
    ChannelPolicyStore().ensure_defaults()
    runner = None
    if get_settings().scheduler_enabled:
        runner = get_scheduler_runner()
        runner.start_background()
    yield
    if runner is not None:
        await runner.stop()
    await get_session_coordinator().shutdown()
    await get_run_manager().shutdown(timeout_sec=5.0)
    await close_shared_ssh_pool()


from app.core.version_info import app_version

app = FastAPI(
    title=settings.app_name,
    description="My own modular AI Agent",
    version=app_version(),
    lifespan=lifespan,
)

_cors_origins = [
    origin.strip() for origin in settings.cors_allow_origins.split(",") if origin.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(health.router)
app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(agent.router, prefix="/api")
app.include_router(shared_sessions.router, prefix="/api")
app.include_router(shared_events.router, prefix="/api")
app.include_router(workspace.router, prefix="/api")
app.include_router(workspace_nodes.router, prefix="/api")
app.include_router(workspace_nodes_admin.router, prefix="/api")
app.include_router(workspace_ops.router, prefix="/api")
app.include_router(workspace_attach.router, prefix="/api")
app.include_router(attachments.router, prefix="/api")
app.include_router(preview_file.router, prefix="/api")
app.include_router(workspace_preview.router, prefix="/api")
app.include_router(workspace_preview_fix.router, prefix="/api")
app.include_router(workspace_preview_projects.router, prefix="/api")
app.include_router(workspace_browser.router, prefix="/api")
app.include_router(workspace_search.router, prefix="/api")
app.include_router(workspace_terminal.router, prefix="/api")
app.include_router(channels.router, prefix="/api")
app.include_router(commands.router, prefix="/api")
app.include_router(custom_commands.router, prefix="/api")
app.include_router(agent_tools.router, prefix="/api")
app.include_router(agent_tasks.router, prefix="/api")
app.include_router(settings_routes.router, prefix="/api")
app.include_router(settings_providers.router, prefix="/api")
app.include_router(settings_agent.router, prefix="/api")
app.include_router(updates_routes.router, prefix="/api")
app.include_router(vault.router, prefix="/api")
app.include_router(voice.router, prefix="/api")
app.include_router(scheduler.router, prefix="/api")
app.include_router(ui_proposals.router, prefix="/api/agent/ui", tags=["ui-proposals"])
app.include_router(whatsapp.router)


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    """Send the browser to the chat UI."""
    return RedirectResponse(url="/ui/")


class _NoCacheStaticFiles(StaticFiles):
    """Serve /ui/ assets with Cache-Control: no-cache for ETag/304 revalidation."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if WEB_DIR.is_dir():
    app.mount(
        "/ui",
        _NoCacheStaticFiles(directory=str(WEB_DIR), html=True),
        name="ui",
    )


_MOBILE_MISSING_HTML = (
    "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<title>Mobile web app — NoneIT Agent</title></head><body>"
    "<h1>Mobile web build not found</h1>"
    "<p>Build it once with <code>npm --prefix mobile exec expo export -p web</code>, "
    "then reload this page.</p>"
    "<p><a href=\"/ui/\">Open the web UI</a></p></body></html>"
)


def _mobile_ready() -> bool:
    return MOBILE_DIR.is_dir() and (MOBILE_DIR / "index.html").is_file()


@app.get("/connect", include_in_schema=False)
async def mobile_connect_route() -> HTMLResponse:
    """Serve the mobile connect deep link; it opens the exported app's connect screen."""
    if not _mobile_ready():
        return HTMLResponse(_MOBILE_MISSING_HTML, status_code=200)
    return HTMLResponse(
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Connect — NoneIT Agent</title>"
        "<meta http-equiv=\"refresh\" content=\"0;url=/mobile/connect\">"
        "<link rel=\"canonical\" href=\"/mobile/connect\">"
        "</head><body><p>Opening <a href=\"/mobile/connect\">Connect</a>…</p>"
        "<script>window.location.replace(\"/mobile/connect\");</script>"
        "</body></html>",
        status_code=200,
    )


@app.get("/mobile", include_in_schema=False)
@app.get("/mobile/{path:path}", include_in_schema=False)
async def mobile_web_app(path: str = ""):
    """Serve the exported Expo web app; unknown paths fall back to its SPA shell."""
    if not _mobile_ready():
        return HTMLResponse(_MOBILE_MISSING_HTML, status_code=200)
    mobile_root = MOBILE_DIR.resolve()
    mobile_index = mobile_root / "index.html"
    candidate = (mobile_root / path).resolve() if path else mobile_index
    if path and mobile_root in candidate.parents and candidate.is_file():
        return FileResponse(candidate)
    return FileResponse(mobile_index)
