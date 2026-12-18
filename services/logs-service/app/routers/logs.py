"""Routes /v1/logs/* : recherche, vue par trace, statistiques, liste des services (rôle admin).

Entrées : filtres en paramètres de requête (service et level répétables, language, category, trace_id, text, start, end,
limit), trace_id en chemin, window_minutes.
Sorties : JSON de services/log_search_service.py (422 INVALID_FILTER / INVALID_RANGE, 502 LOG_BACKEND_ERROR).
"""
from datetime import datetime

from fastapi import APIRouter, Query, Request

from ..security.roles import ADMIN
from ..services import log_search_service

router = APIRouter()


@router.get("/v1/logs/search", dependencies=[ADMIN])
async def search(request: Request, service: list[str] | None = Query(None), level: list[str] | None = Query(None), language: str | None = None,
                 category: str | None = None, trace_id: str | None = None, text: str | None = None,
                 start: datetime | None = None, end: datetime | None = None, limit: int = 200):
    return await log_search_service.search(request.app.state.loki, service, level, language, category, trace_id, text, start, end, limit)


@router.get("/v1/logs/trace/{trace_id}", dependencies=[ADMIN])
async def by_trace(trace_id: str, request: Request):
    """Tous les logs d'une même requête, tous services et tous langages confondus, dans l'ordre."""
    return await log_search_service.by_trace(request.app.state.loki, trace_id)


@router.get("/v1/logs/stats", dependencies=[ADMIN])
async def stats(request: Request, window_minutes: int = 15):
    """Nombre de lignes par service et par niveau sur la fenêtre (erreurs en tête)."""
    return await log_search_service.stats(request.app.state.loki, window_minutes)


@router.get("/v1/logs/services", dependencies=[ADMIN])
async def services(request: Request):
    return await log_search_service.services(request.app.state.loki)
