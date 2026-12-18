"""Endpoints /v1/reservations du service Stock (équivalent d'un controller Spring). Aucune logique métier.

Entrées : appels de svc-orders (Saga) avec le scope inventory:reserve ; en-tête Idempotency-Key sur POST.
Sorties : {reservation_id, status} : 201 à la création, 200 sur rejeu ; 404, 409 (services/reservation_service.py).
"""
from fastapi import APIRouter, Header, Request, Response
from watchstore_common.security import require_role

from ..services import reservation_service

router = APIRouter()


@router.post("/v1/reservations", status_code=201, dependencies=[require_role("admin", "service_account", scope="inventory:reserve")])
async def reserve(request: Request, body: dict, response: Response, idempotency_key: str = Header(...)):
    code, result = await reservation_service.reserve(request.app.state.pool, body, idempotency_key)
    if code != 201:
        response.status_code = code
    return result


@router.post("/v1/reservations/{reservation_id}/release", dependencies=[require_role("admin", "service_account", scope="inventory:reserve")])
async def release(request: Request, reservation_id: str):
    return await reservation_service.close_reservation(request.app.state.pool, reservation_id, "released", "stock_released")


@router.post("/v1/reservations/{reservation_id}/confirm", dependencies=[require_role("admin", "service_account", scope="inventory:reserve")])
async def confirm(request: Request, reservation_id: str):
    return await reservation_service.close_reservation(request.app.state.pool, reservation_id, "confirmed", "stock_shipped")
