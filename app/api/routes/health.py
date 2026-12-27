from fastapi import APIRouter

from app.core.version_info import app_version, get_git_short_sha

router = APIRouter()


@router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "noneit-agent",
        "version": app_version(),
        "git_sha": get_git_short_sha(),
    }
