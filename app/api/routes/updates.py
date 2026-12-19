"""HTTP routes for GUI update notification and one-click update."""
from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from app.core.updater import apply_update, get_update_status
from app.security import Role, require_auth

router = APIRouter()


@router.get("/updates/status")
async def update_status(
    refresh: bool = Query(default=False),
    _auth=Depends(require_auth(Role.READER)),
) -> Dict[str, Any]:
    """Return local version and whether the remote has newer commits."""
    return get_update_status(refresh=refresh)


@router.post("/updates/apply")
async def update_apply(
    _auth=Depends(require_auth(Role.ADMIN)),
) -> Dict[str, Any]:
    """Safely fast-forward pull updates when the working tree is clean."""
    return apply_update()
