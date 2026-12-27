from fastapi import APIRouter

from app.version_info import app_version

router = APIRouter()


@router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "noneit-agent",
        "version": app_version(),
    }
