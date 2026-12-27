from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import (
    agent,
    auth,
    channels,
    chat,
    commands,
    health,
    scheduler,
    settings as settings_routes,
    settings_providers,
    shared_sessions,
    attachments,
    ui_proposals,
    updates as updates_routes,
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

app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(agent.router, prefix="/api")
app.include_router(shared_sessions.router, prefix="/api")
app.include_router(workspace.router, prefix="/api")
app.include_router(workspace_nodes.router, prefix="/api")
app.include_router(workspace_nodes_admin.router, prefix="/api")
app.include_router(workspace_ops.router, prefix="/api")
app.include_router(workspace_attach.router, prefix="/api")
app.include_router(attachments.router, prefix="/api")
app.include_router(workspace_preview.router, prefix="/api")
app.include_router(workspace_preview_fix.router, prefix="/api")
app.include_router(workspace_preview_projects.router, prefix="/api")
app.include_router(workspace_browser.router, prefix="/api")
app.include_router(workspace_search.router, prefix="/api")
app.include_router(workspace_terminal.router, prefix="/api")
app.include_router(channels.router, prefix="/api")
app.include_router(commands.router, prefix="/api")
app.include_router(settings_routes.router, prefix="/api")
app.include_router(settings_providers.router, prefix="/api")
app.include_router(updates_routes.router, prefix="/api")
app.include_router(voice.router, prefix="/api")
app.include_router(scheduler.router, prefix="/api")
app.include_router(ui_proposals.router, prefix="/api/agent/ui", tags=["ui-proposals"])
app.include_router(whatsapp.router)


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    """Send the browser to the chat UI."""
    return RedirectResponse(url="/ui/")


if WEB_DIR.is_dir():
    app.mount(
        "/ui",
        StaticFiles(directory=str(WEB_DIR), html=True),
        name="ui",
    )


if MOBILE_DIR.is_dir():
    _MOBILE_ROOT = MOBILE_DIR.resolve()
    _MOBILE_INDEX = _MOBILE_ROOT / "index.html"

    @app.get("/mobile", include_in_schema=False)
    @app.get("/mobile/{path:path}", include_in_schema=False)
    async def mobile_web_app(path: str = "") -> FileResponse:
        """Serve the exported Expo web app; unknown paths fall back to its SPA shell."""
        candidate = (_MOBILE_ROOT / path).resolve() if path else _MOBILE_INDEX
        if path and _MOBILE_ROOT in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_MOBILE_INDEX)
