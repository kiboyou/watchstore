"""Accès au schéma orders. Toute écriture métier écrit aussi son événement outbox dans la MÊME transaction.

Entrées : une connexion ou le pool asyncpg (fournis par services/order_service.py et services/saga.py), identifiants de commande, statuts.
Sorties : lignes des tables orders, order_lines, order_status_history, idempotency_keys et outbox
  (data/databases/postgres/sql/01_orders.sql) ; corps Order du contrat (load_order).
Événements outbox (publiés dans Kafka par Debezium, ADR-018) : order_created, order_paid, order_payment_failed,
  order_cancelled, order_status_changed -> watchstore.orders.v1 ; shipment_created -> watchstore.shipments.v1
  (aggregate_type="shipments").
Règles : la machine à états des changements manuels vient de models/order_status.py ; transition(only_from=...) empêche une double
  finalisation Saga / réconciliation ; la réponse finale de POST /v1/orders est figée dans idempotency_keys
  (même transaction que le changement de statut) pour les rejeux.
"""
import json
from uuid import UUID

import asyncpg
from fastapi.encoders import jsonable_encoder
from watchstore_common.errors import ApiError
from watchstore_common.events import write_outbox

from ..exceptions.errors import IdempotencyConflict
from ..models.order_status import MANUAL_TRANSITIONS, check_transition

__all__ = ["MANUAL_TRANSITIONS", "IdempotencyConflict", "check_transition"]   # réexportés : la Saga et les tests les lisent ici


async def load_order(conn, order_id: UUID) -> dict | None:
    """Corps de réponse Order (contrat). conn peut être une connexion ou le pool."""
    o = await conn.fetchrow("SELECT * FROM orders WHERE order_id = $1", order_id)
    if o is None:
        return None
    lines = await conn.fetch("SELECT product_id, product_name, unit_price_cents, quantity, line_total_cents FROM order_lines WHERE order_id = $1", order_id)
    hist = await conn.fetch("SELECT from_status, to_status, reason, changed_at FROM order_status_history WHERE order_id = $1 ORDER BY changed_at, id", order_id)
    return jsonable_encoder({**dict(o), "lines": [dict(ln) for ln in lines], "history": [dict(h) for h in hist]})


async def find_by_idempotency_key(conn: asyncpg.Connection, key: str):
    return await conn.fetchrow("SELECT request_hash, order_id, response_code, response_body FROM idempotency_keys WHERE idem_key = $1", key)


async def create_pending_order(conn: asyncpg.Connection, *, idem_key: str, request_hash: str, customer_id: UUID,
                               lines: list[dict], total_cents: int, shipping: dict | None = None) -> asyncpg.Record:
    """Commande + lignes + historique + outbox + clé d'idempotence : tout ou rien.
    Une requête concurrente avec la même clé attend le commit de la première sur la clé primaire,
    puis échoue (IdempotencyConflict) : sa transaction est annulée, rien n'est créé en double."""
    try:
        async with conn.transaction():
            order = await conn.fetchrow(
                "INSERT INTO orders (customer_id, total_cents, ship_address, ship_postal_code, ship_city) "
                "VALUES ($1, $2, $3, $4, $5) RETURNING order_id, created_at, order_ref",
                customer_id, total_cents, *((shipping or {}).get(k) for k in ("address", "postal_code", "city")))
            # response_code 202 + response_body NULL = traitement en cours
            await conn.execute("INSERT INTO idempotency_keys (idem_key, request_hash, order_id, response_code) VALUES ($1, $2, $3, 202)",
                               idem_key, request_hash, order["order_id"])
            await conn.executemany(
                "INSERT INTO order_lines (order_id, order_created_at, product_id, product_name, unit_price_cents, quantity) "
                "VALUES ($1, $2, $3, $4, $5, $6)",
                [(order["order_id"], order["created_at"], ln["product_id"], ln["product_name"], ln["unit_price_cents"], ln["quantity"]) for ln in lines])
            await conn.execute("INSERT INTO order_status_history (order_id, to_status, reason) VALUES ($1, 'pending', 'created')", order["order_id"])
            await _outbox(conn, order["order_id"], "order_created",
                          {"order_id": str(order["order_id"]), "customer_id": str(customer_id), "total_cents": total_cents,
                           "lines": [{"product_id": ln["product_id"], "quantity": ln["quantity"], "unit_price_cents": ln["unit_price_cents"]} for ln in lines],
                           "created_at": order["created_at"].isoformat()})
    except asyncpg.UniqueViolationError as exc:
        if exc.constraint_name == "idempotency_keys_pkey":
            raise IdempotencyConflict(idem_key) from None
        raise
    return order


async def transition(conn: asyncpg.Connection, order_id: UUID, to_status: str, reason: str, *, event_type: str,
                     response_code: int | None = None, error: dict | None = None, only_from: tuple[str, ...] | None = None,
                     reservation_id: UUID | None = None, payment_id: UUID | None = None) -> dict | None:
    """Changement de statut posé par la Saga ou la réconciliation.
    only_from : ne rien faire si le statut courant n'en fait pas partie (renvoie None) ; évite qu'une Saga lente
    et la réconciliation finalisent deux fois la même commande.
    response_code : la réponse finale de POST /v1/orders (code + corps) est figée pour les rejeux, dans la même transaction."""
    async with conn.transaction():
        prev = await conn.fetchval(
            "UPDATE orders o SET status = $2::order_status, updated_at = now(), "
            "reservation_id = COALESCE($3, reservation_id), payment_id = COALESCE($4, payment_id) "
            "FROM (SELECT status FROM orders WHERE order_id = $1 FOR UPDATE) old "
            "WHERE o.order_id = $1 AND ($5::text[] IS NULL OR old.status::text = ANY($5::text[])) RETURNING old.status",
            order_id, to_status, reservation_id, payment_id, list(only_from) if only_from else None)
        if prev is None:
            return None
        await conn.execute("INSERT INTO order_status_history (order_id, from_status, to_status, reason) VALUES ($1, $2, $3, $4)",
                           order_id, prev, to_status, reason)
        await _outbox(conn, order_id, event_type, {"order_id": str(order_id), "status": to_status, "reason": reason})
        body = error if error is not None else await load_order(conn, order_id)
        if response_code is not None:
            await save_response(conn, order_id, response_code, body)
    return body


async def save_response(conn, order_id: UUID, response_code: int, body: dict) -> None:
    """Fige la réponse de POST /v1/orders : un rejeu renverra exactement ce code et ce corps."""
    await conn.execute("UPDATE idempotency_keys SET response_code = $2, response_body = $3::jsonb WHERE order_id = $1",
                       order_id, response_code, json.dumps(jsonable_encoder(body)))


async def attach_ids(conn, order_id: UUID, *, reservation_id: UUID | None = None, payment_id: UUID | None = None) -> None:
    """Mémorise les identifiants obtenus sans changer le statut (aide la réconciliation et le support)."""
    await conn.execute("UPDATE orders SET reservation_id = COALESCE($2, reservation_id), payment_id = COALESCE($3, payment_id), "
                       "updated_at = now() WHERE order_id = $1", order_id, reservation_id, payment_id)


async def change_status(conn: asyncpg.Connection, order_id: UUID, to_status: str, reason: str, actor: str,
                        system: frozenset[str] | None = None) -> str:
    """Changement de statut : manuel (logistique, admin, machine à états MANUAL_TRANSITIONS) ou, avec system, imposé
    par une livraison (system = statuts de départ acceptés : shipped à l'attribution, delivered à la validation par le
    livreur). Statut, historique et événements dans une seule transaction (imbriquée si conn en a déjà une).
    Renvoie l'ancien statut. Expédition : événement supplémentaire routé vers watchstore.shipments.v1."""
    async with conn.transaction():
        o = await conn.fetchrow(
            "SELECT o.order_id, o.created_at, o.order_ref, o.status::text AS status, o.customer_id, o.reservation_id, o.payment_id, "
            "o.total_cents, c.country_code FROM orders o JOIN customers c USING (customer_id) WHERE o.order_id = $1 FOR UPDATE OF o",
            order_id)
        if o is None:
            raise ApiError(404, "NOT_FOUND", "Commande inconnue")
        if system is None:
            check_transition(o["status"], to_status)
        elif o["status"] not in system:
            raise ApiError(409, "NOT_ASSIGNABLE", f"Commande au statut {o['status']} : action impossible")
        await conn.execute("UPDATE orders SET status = $3::order_status, updated_at = now() WHERE order_id = $1 AND created_at = $2",
                           order_id, o["created_at"], to_status)
        await conn.execute("INSERT INTO order_status_history (order_id, from_status, to_status, reason) VALUES ($1, $2::order_status, $3, $4)",
                           order_id, o["status"], to_status, reason)
        payload = {"order_id": str(order_id), "status": to_status, "from_status": o["status"], "reason": reason, "changed_by": actor}
        if to_status == "cancelled":   # le paiement est capturé et le stock déjà sorti : remboursement et retour à traiter
            await _outbox(conn, order_id, "order_cancelled", {**payload, "refund_required": o["payment_id"] is not None,
                                                              "payment_id": _str(o["payment_id"]), "total_cents": o["total_cents"]})
        else:
            await _outbox(conn, order_id, "order_status_changed", payload)
        if to_status == "shipped":
            lines = await conn.fetch("SELECT product_id, quantity FROM order_lines WHERE order_id = $1 ORDER BY line_id", order_id)
            await write_outbox(conn, order_id, "shipment_created", "orders-service",
                               {"order_id": str(order_id), "order_ref": o["order_ref"], "customer_id": str(o["customer_id"]),
                                "reservation_id": _str(o["reservation_id"]), "destination_country": o["country_code"],
                                "lines": [dict(ln) for ln in lines], "shipped_by": actor},
                               aggregate_type="shipments")
    return o["status"]


async def list_orders(pool, status: str | None, limit: int, from_, customer_id: UUID | None, after_at, after_id) -> list:
    """Page de GET /v1/orders, triée par (created_at, order_id) décroissants. limit lignes au plus (l'appelant en demande une de plus).
    Sans from_ : les 30 derniers jours, ou tout l'historique quand customer_id est donné. after_at / after_id : position du curseur."""
    return await pool.fetch(
        "SELECT o.order_id, o.order_ref, c.first_name || ' ' || c.last_name AS customer_name, o.status, "
        "o.total_cents, o.currency, o.created_at FROM orders o JOIN customers c USING (customer_id) "
        "WHERE ($1::order_status IS NULL OR o.status = $1::order_status) AND ($4::uuid IS NULL OR o.customer_id = $4) "
        "AND o.created_at >= COALESCE($3::timestamptz, CASE WHEN $4::uuid IS NULL THEN now() - interval '30 days' ELSE '-infinity' END) "
        "AND ($5::timestamptz IS NULL OR (o.created_at, o.order_id) < ($5::timestamptz, $6::uuid)) "
        "ORDER BY o.created_at DESC, o.order_id DESC LIMIT $2",
        status, limit, from_, customer_id, after_at, after_id)


async def product_was_ordered(pool, product_id: str) -> bool:
    """Vrai si au moins une ligne de commande porte ce produit (le Catalogue refuse alors de le supprimer)."""
    return await pool.fetchval("SELECT EXISTS (SELECT 1 FROM order_lines WHERE product_id = $1)", product_id)


async def order_lines(conn, order_id: UUID) -> list[dict]:
    rows = await conn.fetch("SELECT product_id, quantity FROM order_lines WHERE order_id = $1 ORDER BY line_id", order_id)
    return [dict(r) for r in rows]


async def stale_pending_orders(conn, older_than_s: float, limit: int) -> list[UUID]:
    """Commandes restées pending plus longtemps que la Saga ne peut durer (index idx_orders_status_created)."""
    rows = await conn.fetch("SELECT order_id FROM orders WHERE status = 'pending' AND created_at < now() - make_interval(secs => $1) "
                            "ORDER BY created_at LIMIT $2", float(older_than_s), limit)
    return [r["order_id"] for r in rows]


def _str(v) -> str | None:
    return None if v is None else str(v)


async def _outbox(conn, aggregate_id: UUID, event_type: str, payload: dict) -> None:
    await write_outbox(conn, aggregate_id, event_type, "orders-service", payload)
