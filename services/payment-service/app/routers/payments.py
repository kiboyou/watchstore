"""Endpoints /v1/payments du service Paiement (équivalent d'un controller Spring). Aucune logique métier.

Entrées : appels de svc-orders (Saga, réconciliation) ou d'un admin ; scope payments:charge ; en-tête Idempotency-Key sur POST.
Sorties : Payment JSON du contrat payments.v1 avec le code choisi par services/payment_service.py (201, 200, 402).
"""
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from watchstore_common.security import require_role

from ..services import payment_service

router = APIRouter()


@router.post("/v1/payments", status_code=201, dependencies=[require_role("admin", "service_account", scope="payments:charge")])
async def charge(request: Request, body: dict, response: Response, idempotency_key: str = Header(...)):
    code, result = await payment_service.charge(request.app.state.pool, request.app.state.stripe, body, idempotency_key)
    response.status_code = code
    return result


# Lecture : même scope que l'encaissement (svc-orders n'a que payments:charge, cf. docs/security/rbac_matrix.md)
@router.get("/v1/payments", dependencies=[require_role("admin", "service_account", scope="payments:charge")])
async def payments_of_order(request: Request, order_id: UUID):
    return await payment_service.payments_of_order(request.app.state.pool, order_id)


@router.get("/v1/payments/{payment_id}", dependencies=[require_role("admin", "service_account", scope="payments:charge")])
async def get_payment(request: Request, payment_id: UUID):
    return await payment_service.get_payment(request.app.state.pool, payment_id)
