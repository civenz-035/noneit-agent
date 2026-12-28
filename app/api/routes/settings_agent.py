"""Agent settings routes: default work mode, default worker, router model."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.core.work_modes import WORK_MODES, default_mode, normalize_mode
from app.core.workers import AUTO_WORKER, WORKERS, default_worker, normalize_worker
from app.security import Role, require_auth
from app.settings_store import clear_override, set_override

router = APIRouter(prefix="/settings/agent", tags=["settings-agent"])


class AgentSettingsUpdate(BaseModel):
    default_mode: Optional[str] = None
    default_worker: Optional[str] = None
    worker_router_model: Optional[str] = None


def _payload() -> Dict[str, Any]:
    settings = get_settings()
    raw_router_model = (settings.worker_router_model or "").strip()
    return {
        "default_mode": default_mode(settings),
        "default_worker": default_worker(settings),
        "worker_router_model": raw_router_model,
        "available_modes": list(WORK_MODES),
        "available_workers": [AUTO_WORKER] + list(WORKERS.keys()),
        "router_model_uses_main_model": not raw_router_model,
    }


@router.get("")
async def get_agent_settings(
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    return _payload()


@router.post("")
async def update_agent_settings(
    payload: AgentSettingsUpdate,
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    if payload.default_mode is not None:
        raw_mode = payload.default_mode.strip().lower()
        if raw_mode:
            mode = normalize_mode(raw_mode)
            if mode is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"default_mode must be one of {', '.join(WORK_MODES)}",
                )
            set_override("DEFAULT_WORK_MODE", mode)
        else:
            clear_override("DEFAULT_WORK_MODE")
    if payload.default_worker is not None:
        raw_worker = payload.default_worker.strip().lower()
        if raw_worker:
            worker = normalize_worker(raw_worker)
            if worker is None:
                raise HTTPException(
                    status_code=400,
                    detail="default_worker must be one of "
                    + ", ".join([AUTO_WORKER] + list(WORKERS.keys())),
                )
            set_override("DEFAULT_WORKER", worker)
        else:
            clear_override("DEFAULT_WORKER")
    if payload.worker_router_model is not None:
        router_model = payload.worker_router_model.strip()
        if router_model:
            set_override("WORKER_ROUTER_MODEL", router_model)
        else:
            clear_override("WORKER_ROUTER_MODEL")
    get_settings.cache_clear()
    return _payload()
