"""Endpoints /v1/dashboard : KPI du jour, courbe horaire, alertes et flux SSE (admin, catalog_manager, analyst, logistics)."""
import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from watchstore_common.security import require_role

from ..repositories import analytics_repository as repo
from ..security.roles import ALL_READERS
from ..services import kpi_service

router = APIRouter(prefix="/v1/dashboard", dependencies=[require_role(*ALL_READERS)])


@router.get("/summary")
async def summary(request: Request):
    return await kpi_service.summary(request.app.state.pool)


@router.get("/orders-hourly")
async def hourly(request: Request, day_offset: int = 0):
    """Une ligne par heure ayant des données ; day_offset = 0 aujourd'hui, 1 hier (jusqu'à 30)."""
    return await kpi_service.hourly(request.app.state.pool, day_offset)


@router.get("/alerts")
async def alerts(request: Request, limit: int = 50):
    return [dict(r) for r in await repo.latest_alerts(request.app.state.pool, min(limit, 200))]


@router.get("/alerts/stream")
async def alerts_stream(request: Request):
    """Server-Sent Events : le front SolidJS reçoit les nouvelles alertes sans recharger la page."""
    pool = request.app.state.pool

    async def gen():
        last = await repo.last_alert_time(pool)
        while True:
            for r in await repo.alerts_after(pool, last):
                last = r["detected_at"]
                yield f"event: alert\ndata: {json.dumps(dict(r), default=str)}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(gen(), media_type="text/event-stream")
