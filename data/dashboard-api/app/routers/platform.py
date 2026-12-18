"""Endpoints /v1/platform (rôle admin) : santé des cibles Prometheus et instantané de la chaîne de données (écran Flux)."""
import httpx
from fastapi import APIRouter
from watchstore_common.security import require_role

from ..services import platform_service

router = APIRouter(prefix="/v1/platform", dependencies=[require_role("admin")])


@router.get("/health")
async def health():
    return await platform_service.health()


@router.get("/pipeline")
async def pipeline():
    """Chaque source est interrogée en parallèle ; une source muette est signalée dans « unavailable »."""
    async with httpx.AsyncClient(timeout=3) as c:
        return await platform_service.pipeline(c)
