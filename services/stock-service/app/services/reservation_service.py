"""Logique métier des réservations : réservation tout ou rien, release et confirm idempotents, expiration (TTL, ADR-012).

Entrées : pool asyncpg (app.state.pool), corps {order_id, lines[{product_id, quantity}]}, Idempotency-Key.
Sorties : (code HTTP, corps {reservation_id, status}) pour reserve ; {reservation_id, status} pour close_reservation ;
  nombre de réservations expirées ; ApiError 404 NOT_FOUND, 409 INSUFFICIENT_STOCK.
Règles : un entrepôt par ligne (celui qui a le plus de disponible) ; Idempotency-Key unique par réservation :
  deux requêtes simultanées avec la même clé donnent une seule réservation, la seconde reçoit 200 et la réservation
  existante ; expiration réservation par réservation, chacune dans sa transaction (logger « inventory »).
"""
import logging

import asyncpg
from watchstore_common.errors import ApiError
from watchstore_common.logs import log

from ..repositories import stock_repository as repo

logger = logging.getLogger("inventory")


def _existing(row) -> tuple[int, dict]:
    return 200, {"reservation_id": str(row["reservation_id"]), "status": row["status"]}


async def reserve(pool, body: dict, idempotency_key: str) -> tuple[int, dict]:
    async with pool.acquire() as conn:
        existing = await repo.find_reservation_by_key(conn, idempotency_key)
        if existing:
            return _existing(existing)
        try:
            async with conn.transaction():
                resa = await repo.insert_reservation(conn, body["order_id"], idempotency_key)
                for line in body["lines"]:
                    # Entrepôt choisi : celui qui a le plus de disponible (règle simple, à documenter)
                    wh = await repo.best_warehouse(conn, line["product_id"], line["quantity"])
                    if wh is None:
                        raise ApiError(409, "INSUFFICIENT_STOCK", line["product_id"])
                    await repo.reserve_line(conn, resa, line["product_id"], wh, line["quantity"])
                    await repo.outbox(conn, wh, "stock_reserved", line["product_id"], {"quantity": line["quantity"]})
        except asyncpg.RaiseError:
            raise ApiError(409, "INSUFFICIENT_STOCK", "Stock insuffisant") from None
        except asyncpg.UniqueViolationError as exc:
            if exc.constraint_name != repo.IDEM_CONSTRAINT:
                raise
            # Requête concurrente avec la même clé : l'INSERT a attendu son commit puis échoué ; sa transaction est
            # annulée (rien n'est réservé deux fois) et on rejoue la réservation enregistrée, comme un rejeu ordinaire.
            return _existing(await repo.find_reservation_by_key(conn, idempotency_key))
    return 201, {"reservation_id": str(resa), "status": "active"}


async def close_reservation(pool, reservation_id: str, to_status: str, event: str, extra: dict | None = None):
    """to_status : released (compensation), expired (TTL dépassé, stock rendu comme une libération) ou confirmed."""
    gives_back = to_status in ("released", "expired")
    async with pool.acquire() as conn, conn.transaction():
        status = await repo.lock_reservation_status(conn, reservation_id)
        if status is None:
            raise ApiError(404, "NOT_FOUND", "Réservation inconnue")
        if status != "active":          # idempotent : déjà libérée, expirée ou confirmée
            return {"reservation_id": str(reservation_id), "status": status}
        for ln in await repo.reservation_lines(conn, reservation_id):
            if gives_back:
                await repo.give_back_line(conn, ln)
            else:   # confirmed : la montre sort du stock
                await repo.ship_line(conn, ln)
            await repo.insert_movement(conn, ln["product_id"], ln["warehouse_id"], ln["quantity"] if gives_back else -ln["quantity"],
                                       "release" if gives_back else "shipment", str(reservation_id))
            await repo.outbox(conn, ln["warehouse_id"], event, ln["product_id"], {"quantity": ln["quantity"], **(extra or {})})
        await repo.set_reservation_status(conn, reservation_id, to_status)
    return {"reservation_id": str(reservation_id), "status": to_status}


async def expire_reservations(pool, batch_size: int) -> int:
    """Un passage de la tâche de fond. Chaque réservation est libérée dans sa propre transaction ; close_reservation revérifie
    le statut sous verrou, donc un confirm concurrent ou un autre réplica ne provoque jamais de double libération."""
    rows = await repo.expiring_reservations(pool, batch_size)
    expired = 0
    for r in rows:
        try:
            res = await close_reservation(pool, r["reservation_id"], "expired", "stock_released", {"reason": "expired", "order_id": str(r["order_id"])})
        except Exception as exc:  # noqa: BLE001  (une réservation en échec n'empêche pas les suivantes)
            log(logger, logging.WARNING, "reservation_expire_failed", reservation_id=str(r["reservation_id"]), error=type(exc).__name__)
            continue
        if res["status"] == "expired":
            expired += 1
            log(logger, logging.INFO, "reservation_expired", reservation_id=str(r["reservation_id"]), order_id=str(r["order_id"]))
    if expired:
        log(logger, logging.INFO, "reservations_expired", count=expired)
    return expired
