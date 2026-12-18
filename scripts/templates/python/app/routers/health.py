"""Route GET /healthz, utilisée par le HEALTHCHECK de l'image."""
from fastapi import APIRouter

from app.core.logging import SERVICE

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    return {"status": "ok", "service": SERVICE}
