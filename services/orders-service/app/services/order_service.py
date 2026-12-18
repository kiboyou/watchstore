"""Logique métier des lectures et des changements manuels du service Commandes (hors Saga, voir saga.py).

Entrées : pool asyncpg (app.state.pool), paramètres déjà validés par les routers, Principal de l'appelant.
Sorties : corps JSON du contrat (Order, page d'OrderSummary avec next_cursor, client) ; ApiError 404, 409, 422.
Règles : annulation avec motif obligatoire (422 REASON_REQUIRED) ; journal d'audit (logger « orders », category=audit)
  pour chaque changement de statut accepté ou refusé ; GET /v1/orders limité à 1..100 lignes, 30 derniers jours par
  défaut (tout l'historique pour un client) ; e-mail client stocké en minuscules (409 EMAIL_TAKEN si déjà pris).
"""
import logging
from datetime import datetime
from uuid import UUID

import asyncpg
from fastapi.encoders import jsonable_encoder
from watchstore_common.errors import ApiError
from watchstore_common.logs import log
from watchstore_common.security import Principal

from ..repositories import customer_repository, delivery_repository
from ..repositories import order_repository as repo
from ..schemas.contract_models import StatusChangeRequest
from .pagination import decode_cursor, encode_cursor

logger = logging.getLogger("orders")


async def create_customer(pool, body: dict) -> dict:
    try:
        cid = await customer_repository.insert_customer(pool, body["email"].lower(), body["first_name"], body["last_name"],
                                                        body.get("phone"), body.get("country_code"))
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "EMAIL_TAKEN", "Email déjà utilisé") from None
    return {"customer_id": str(cid)}


async def find_customer(pool, email: str) -> dict:
    """Recherche par e-mail : la boutique rattache les commandes d'un invité ou d'un compte au même client."""
    row = await customer_repository.find_by_email(pool, email.strip().lower())
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Client inconnu")
    return dict(row)


async def list_orders(pool, status: str | None, limit: int, from_: datetime | None, customer_id: UUID | None, cursor: str | None) -> dict:
    # from (contrat) : borne basse de created_at ; sans elle, les 30 derniers jours (tout l'historique pour un client).
    # Pagination par clé (created_at, order_id) : stable même si des commandes arrivent entre deux pages.
    limit = max(1, min(limit, 100))
    after_at, after_id = decode_cursor(cursor) if cursor else (None, None)
    rows = await repo.list_orders(pool, status, limit + 1, from_, customer_id, after_at, after_id)   # une ligne de plus : y a-t-il une page suivante ?
    items = [dict(r) for r in rows[:limit]]
    more = len(rows) > limit
    return {"items": items, "next_cursor": encode_cursor(items[-1]["created_at"], items[-1]["order_id"]) if more else None}


async def get_order(pool, order_id: UUID, with_code: bool = False) -> dict:
    order = await repo.load_order(pool, order_id)
    if order is None:
        raise ApiError(404, "NOT_FOUND", "Commande inconnue")
    d = await delivery_repository.last_for_order(pool, order_id, with_code)
    order["delivery"] = jsonable_encoder(d) if d else None
    return order


async def change_status(pool, order_id: UUID, body: StatusChangeRequest, p: Principal) -> dict:
    to_status, reason = body.to_status.value, (body.reason or "").strip()
    if to_status == "cancelled" and not reason:
        raise ApiError(422, "REASON_REQUIRED", "Une annulation exige un motif (reason)")
    async with pool.acquire() as conn:
        try:
            prev = await repo.change_status(conn, order_id, to_status, reason or f"manual_{to_status}", p.sub)
        except ApiError as e:
            if e.code == "INVALID_STATUS_TRANSITION":
                log(logger, logging.WARNING, "order_status_change_refused", category="audit", order_id=str(order_id),
                    to_status=to_status, user_sub=p.sub)
            raise
    log(logger, logging.INFO, "order_status_changed", category="audit", order_id=str(order_id), from_status=prev,
        to_status=to_status, reason=reason or None, user_sub=p.sub)
    return await get_order(pool, order_id)


async def product_was_ordered(pool, product_id: str) -> dict:
    return {"ordered": await repo.product_was_ordered(pool, product_id)}
