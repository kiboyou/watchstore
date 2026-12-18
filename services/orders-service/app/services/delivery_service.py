"""Livraisons : la logistique confie une commande à un livreur, le livreur la valide avec le code du client.

Règles :
- attribution (admin, logistics) : commande paid ou preparing -> shipped (shipment_created publié), ou shipped dont la
  dernière livraison est en échec / verrouillée -> nouvelle livraison ; un livreur inactif ne reçoit rien ; une seule
  livraison en cours par commande ; code à 4 chiffres tiré par secrets (montré au client par la boutique, jamais au
  livreur ni à la logistique) ;
- validation (courier, ses livraisons) : code juste -> livraison delivered + commande delivered ; code faux -> 422
  WRONG_CODE, au 5e -> livraison locked (423), à réattribuer ; comparaison en temps constant (hmac.compare_digest) ;
- échec (courier) : livraison failed avec le motif, commande toujours shipped.
Toutes les écritures d'une action sont dans une transaction ; chaque action est journalisée (audit).
"""
import hmac
import logging
import secrets
from uuid import UUID

from watchstore_common.errors import ApiError
from watchstore_common.logs import log
from watchstore_common.security import Principal

from ..repositories import delivery_repository as repo
from ..repositories import order_repository

logger = logging.getLogger("orders")
MAX_ATTEMPTS = 5


async def create_courier(pool, body: dict, p: Principal) -> dict:
    c = await repo.create_courier(pool, UUID(str(body["courier_id"])), body["name"].strip(),
                                  (body.get("phone") or None), (body.get("zone") or None))
    if c is None:
        raise ApiError(409, "COURIER_EXISTS", "Ce livreur est déjà enregistré")
    log(logger, logging.INFO, "courier_created", category="audit", courier_id=str(c["courier_id"]), user_sub=p.sub)
    return dict(c) | {"open_deliveries": 0, "delivered_today": 0}


async def set_active(pool, courier_id: UUID, active: bool, p: Principal) -> dict:
    c = await repo.set_courier_active(pool, courier_id, active)
    if c is None:
        raise ApiError(404, "NOT_FOUND", "Livreur inconnu")
    log(logger, logging.INFO, "courier_updated", category="audit", courier_id=str(courier_id), active=active, user_sub=p.sub)
    return dict(c)


async def assign(pool, order_id: UUID, courier_id: UUID, p: Principal) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        courier = await repo.get_courier(conn, courier_id)
        if courier is None:
            raise ApiError(404, "NOT_FOUND", "Livreur inconnu")
        if not courier["active"]:
            raise ApiError(409, "COURIER_INACTIVE", f"{courier['name']} est désactivé")
        order = await conn.fetchrow("SELECT order_ref, status::text AS status FROM orders WHERE order_id = $1", order_id)
        if order is None:
            raise ApiError(404, "NOT_FOUND", "Commande inconnue")
        last = await repo.last_for_order(conn, order_id, with_code=False)
        if last and last["status"] == "assigned":
            raise ApiError(409, "ALREADY_ASSIGNED", f"Déjà confiée à {last['courier_name']}")
        if order["status"] in ("paid", "preparing"):
            await order_repository.change_status(conn, order_id, "shipped", f"remise au livreur {courier['name']}", p.sub,
                                                 system=frozenset({"paid", "preparing"}))
        elif not (order["status"] == "shipped" and last and last["status"] in ("failed", "locked")):
            raise ApiError(409, "NOT_ASSIGNABLE", f"Commande au statut {order['status']} : attribution impossible")
        did = await repo.insert(conn, order_id, order["order_ref"], courier_id, f"{secrets.randbelow(10000):04d}", p.sub)
        d = await repo.get_delivery(conn, did)
    log(logger, logging.INFO, "delivery_assigned", category="audit", order_id=str(order_id), courier_id=str(courier_id),
        user_sub=p.sub)
    return d


async def _own_open(conn, delivery_id: UUID, p: Principal):
    d = await repo.lock_for_update(conn, delivery_id)
    if d is None or str(d["courier_id"]) != p.sub:      # la livraison d'un autre livreur n'existe pas pour lui
        raise ApiError(404, "NOT_FOUND", "Livraison inconnue")
    if d["status"] == "locked":
        raise ApiError(423, "DELIVERY_LOCKED", "Trop de codes faux : livraison bloquée, contactez la logistique")
    if d["status"] != "assigned":
        raise ApiError(409, "NOT_OPEN", "Cette livraison est déjà close")
    return d


async def confirm(pool, delivery_id: UUID, body: dict, p: Principal) -> dict:
    code = str(body.get("code", "")).strip()
    async with pool.acquire() as conn:
        async with conn.transaction():
            d = await _own_open(conn, delivery_id, p)
            ok = len(code) == 4 and hmac.compare_digest(code, d["code"])
            if ok:
                await repo.close(conn, delivery_id, "delivered", (body.get("recipient_name") or "").strip() or None,
                                 (body.get("note") or "").strip() or None)
                await order_repository.change_status(conn, d["order_id"], "delivered", "livraison validée par le livreur "
                                                     "(code client)", p.sub, system=frozenset({"shipped"}))
            else:
                attempts = await repo.wrong_code(conn, delivery_id)
                if attempts >= MAX_ATTEMPTS:
                    await repo.close(conn, delivery_id, "locked", note="5 codes faux")
        if not ok:
            log(logger, logging.WARNING, "delivery_wrong_code", category="audit", delivery_id=str(delivery_id),
                attempts=attempts, user_sub=p.sub)
            if attempts >= MAX_ATTEMPTS:
                raise ApiError(423, "DELIVERY_LOCKED", "Trop de codes faux : livraison bloquée, contactez la logistique")
            left = MAX_ATTEMPTS - attempts
            raise ApiError(422, "WRONG_CODE", f"Code incorrect. Encore {left} essai{'s' if left > 1 else ''}.")
        log(logger, logging.INFO, "delivery_confirmed", category="audit", delivery_id=str(delivery_id), user_sub=p.sub)
        return await repo.get_delivery(conn, delivery_id)


async def fail(pool, delivery_id: UUID, reason: str, p: Principal) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ApiError(422, "REASON_REQUIRED", "Indiquez pourquoi la livraison est impossible")
    async with pool.acquire() as conn:
        async with conn.transaction():
            await _own_open(conn, delivery_id, p)
            await repo.close(conn, delivery_id, "failed", note=reason[:300])
        log(logger, logging.INFO, "delivery_failed", category="audit", delivery_id=str(delivery_id), user_sub=p.sub)
        return await repo.get_delivery(conn, delivery_id)
