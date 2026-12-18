"""Endpoints /v1/customers du service Commandes (création et recherche par e-mail). Aucune logique métier.

Entrées : requêtes HTTP de la boutique (svc-web) ou d'un admin ; scope orders:create.
Sorties : {customer_id} (201) ; fiche client ; erreurs 404 NOT_FOUND, 409 EMAIL_TAKEN (services/order_service.py).
"""
from fastapi import APIRouter, Request
from watchstore_common.security import require_role

from ..services import order_service

router = APIRouter()


@router.post("/v1/customers", status_code=201, dependencies=[require_role("admin", "service_account", scope="orders:create")])
async def create_customer(request: Request, body: dict):
    return await order_service.create_customer(request.app.state.pool, body)


@router.get("/v1/customers", dependencies=[require_role("admin", "service_account", scope="orders:create")])
async def find_customer(request: Request, email: str):
    """Recherche par e-mail : la boutique rattache les commandes d'un invité ou d'un compte au même client."""
    return await order_service.find_customer(request.app.state.pool, email)
