"""Routes du journal d'audit : GET /v1/audit (lecture filtrée) et GET /v1/audit/verify (vérification de la chaîne), rôle admin.

Entrées : action, user_sub, limit (500 au plus).
Sorties : JSON de services/audit_service.py.
"""
from fastapi import APIRouter, Request

from ..security.roles import ADMIN
from ..services import audit_service

router = APIRouter()


@router.get("/v1/audit", dependencies=[ADMIN])
async def audit(request: Request, action: str | None = None, user_sub: str | None = None, limit: int = 100):
    return await audit_service.list_entries(request.app.state.pool, action, user_sub, limit)


@router.get("/v1/audit/verify", dependencies=[ADMIN])
async def audit_verify(request: Request):
    """Recalcule toute la chaîne : preuve qu'aucune entrée n'a été modifiée ou supprimée."""
    return await audit_service.verify_chain(request.app.state.pool)
