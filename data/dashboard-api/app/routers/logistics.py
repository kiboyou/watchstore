"""Endpoint /v1/logistics/warehouses/fill-rate : dernière mesure de remplissage de chaque entrepôt (job warehouse_fill)."""
from fastapi import APIRouter, Request
from watchstore_common.security import require_role

from ..repositories import analytics_repository as repo
from ..security.roles import LOGISTICS_READERS

router = APIRouter()


@router.get("/v1/logistics/warehouses/fill-rate", dependencies=[require_role(*LOGISTICS_READERS)])
async def fill_rate(request: Request):
    return [dict(r) for r in await repo.warehouse_fill(request.app.state.pool)]
