"""Endpoints /v1/orders et /v1/order-lines du service Commandes (équivalent d'un controller Spring). Aucune logique métier.

Entrées : requêtes HTTP (Traefik, svc-catalog, boutique svc-web) ; JWT revérifié par require_role (rôle + scope) ;
  en-tête Idempotency-Key (8 à 64 caractères) obligatoire sur POST /v1/orders.
Sorties : réponses JSON du contrat orders.v1 ; en-tête Idempotent-Replayed: true quand la réponse est un rejeu figé.
Délègue à services/saga.py (création) et services/order_service.py (lectures, changement de statut).
"""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from watchstore_common.security import Principal, require_role

from ..schemas.contract_models import CreateOrderRequest, StatusChangeRequest
from ..services import order_service

router = APIRouter()


@router.post("/v1/orders", status_code=201, dependencies=[require_role("admin", "service_account", scope="orders:create")])
async def create_order(request: Request, body: CreateOrderRequest, idempotency_key: str = Header(..., min_length=8, max_length=64)):
    # Rejeu : code et corps de la première réponse (figés en base), même pour 402, 409 ou 503
    result = await request.app.state.saga.run(idempotency_key, body)
    return JSONResponse(result.body, status_code=result.http_status,
                        headers={"Idempotent-Replayed": "true"} if result.replayed else None)


@router.get("/v1/orders", dependencies=[require_role("admin", "analyst", "logistics", "service_account")])
async def list_orders(request: Request, status: str | None = None, limit: int = 20, from_: datetime | None = Query(None, alias="from"),
                      customer_id: UUID | None = None, cursor: str | None = None):
    return await order_service.list_orders(request.app.state.pool, status, limit, from_, customer_id, cursor)


@router.get("/v1/orders/{order_id}")
async def get_order(request: Request, order_id: UUID,
                    p: Principal = require_role("admin", "analyst", "logistics", "service_account")):
    # Le code de livraison n'est renvoyé qu'à la boutique (compte technique), qui le montre au client
    return await order_service.get_order(request.app.state.pool, order_id, with_code="service_account" in p.roles)


@router.patch("/v1/orders/{order_id}/status")
async def change_status(request: Request, order_id: UUID, body: StatusChangeRequest, p: Principal = require_role("admin", "logistics")):
    return await order_service.change_status(request.app.state.pool, order_id, body, p)


@router.get("/v1/order-lines/exists", dependencies=[require_role("admin", "service_account", scope="orders:exists")])
async def product_was_ordered(request: Request, product_id: str):
    return await order_service.product_was_ordered(request.app.state.pool, product_id)
