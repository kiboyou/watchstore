"""Endpoint interne /v1/fraud/customers/{customer_id} (sans route Traefik) : appelé par la boutique avant de payer.

Rôles : admin, ou service_account avec le scope fraud:read (compte svc-web).
"""
from fastapi import APIRouter, Request
from watchstore_common.security import require_role

from ..services import fraud_service

router = APIRouter()


@router.get("/v1/fraud/customers/{customer_id}", dependencies=[require_role("admin", "service_account", scope="fraud:read")])
async def fraud_status(request: Request, customer_id: str):
    return await fraud_service.status(request.app.state.pool, customer_id)
