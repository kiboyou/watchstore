"""Commande et paiement (Saga de Commandes) et suivi d'une commande sans compte.

Entrées : app.state (clients orders et dashboard), corps Checkout, réponse HTTP (statut 201 ou 202 recopié d'Orders),
e-mail et référence de commande (suivi).
Sorties : {order_id, order_ref, status, total_cents} ; détail d'une commande (suivi, avec adresse et livraison : livreur et
code à donner au livreur) ; ApiError 402 PAYMENT_REFUSED, 403 CARD_BLOCKED (3 refus de la même carte en 30 min),
403 PAYMENT_BLOCKED, 404 NOT_FOUND, 409 (code d'Orders), 502 CUSTOMER_ERROR / ORDER_ERROR.
Règles : le client est retrouvé ou créé par son e-mail (409 d'Orders = créé entre-temps, relu) ; un client bloqué par la
fraude est refusé sans appel à la Saga ; la clé d'idempotence web-<checkout_id> rend le paiement non rejouable ; le suivi
exige l'e-mail ET la référence et parcourt tout l'historique.
"""
import logging

from fastapi import Response
from watchstore_common.errors import ApiError
from watchstore_common.logs import log

from ..clients import orders_client
from ..clients.dashboard_client import is_blocked
from ..schemas.checkout import Checkout
from . import card_guard

logger = logging.getLogger("shop")


async def customer_for(state, body: Checkout) -> str:
    if cid := await orders_client.find_customer(state.orders, str(body.email)):
        return str(cid)
    r = await orders_client.create_customer(state.orders, {
        "email": str(body.email), "first_name": body.first_name, "last_name": body.last_name,
        "phone": body.phone, "country_code": body.country_code})
    if r.status_code == 409:                                   # créé entre-temps par une requête concurrente
        return str(await orders_client.find_customer(state.orders, str(body.email)))
    if r.status_code != 201:
        raise ApiError(502, "CUSTOMER_ERROR", "Impossible d'enregistrer vos coordonnées")
    return r.json()["customer_id"]


async def checkout(state, body: Checkout, response: Response) -> dict:
    fp = body.payment.card_fingerprint
    if await card_guard.is_blocked(state.pool, fp):
        log(logger, logging.WARNING, "checkout_blocked_card")
        raise ApiError(403, "CARD_BLOCKED", "Cette carte a été refusée plusieurs fois. Pour votre sécurité, elle est bloquée "
                                            "30 minutes : utilisez une autre carte ou réessayez plus tard.")
    cid = await customer_for(state, body)
    if await is_blocked(state.dashboard, cid):
        log(logger, logging.WARNING, "checkout_blocked_fraud", customer_id=cid)
        raise ApiError(403, "PAYMENT_BLOCKED", "Paiement temporairement bloqué pour votre sécurité. Contactez notre service client.")
    r = await orders_client.create_order(state.orders, body.checkout_id, {
        "customer_id": cid, "lines": [ln.model_dump() for ln in body.lines], "shipping": body.shipping.model_dump(),
        "payment": body.payment.model_dump(exclude_none=True)})
    data = r.json()
    if r.status_code in (201, 202):
        response.status_code = r.status_code
        return {"order_id": data["order_id"], "order_ref": data["order_ref"], "status": data["status"], "total_cents": data["total_cents"]}
    if r.status_code == 402:
        await card_guard.record_failure(state.pool, fp)
        raise ApiError(402, "PAYMENT_REFUSED", "Votre paiement a été refusé. Vérifiez votre carte ou essayez-en une autre.")
    if r.status_code == 409:
        code = data.get("code", "CONFLICT")
        msg = {"INSUFFICIENT_STOCK": "Une montre de votre panier n'est plus disponible en quantité suffisante.",
               "PRODUCT_UNAVAILABLE": "Une montre de votre panier n'est plus en vente.",
               "IDEMPOTENCY_IN_PROGRESS": "Votre paiement est déjà en cours de traitement."}.get(code, "Commande impossible pour le moment.")
        raise ApiError(409, code, msg)
    raise ApiError(502, "ORDER_ERROR", "Commande impossible pour le moment, réessayez dans un instant.")


async def lookup(state, email: str, ref: str) -> dict:
    """Suivi d'une commande sans compte : l'e-mail ET la référence doivent correspondre."""
    cid = await orders_client.find_customer(state.orders, email)
    if cid:
        hit = None
        async for o in orders_client.customer_orders(state.orders, cid):            # s'arrête dès que la référence est trouvée
            if o["order_ref"].upper() == ref.strip().upper():
                hit = o
                break
        if hit:
            d = await orders_client.get_order(state.orders, hit["order_id"])
            out = {k: d.get(k) for k in ("order_ref", "status", "total_cents", "currency", "created_at", "lines", "history",
                                         "ship_address", "ship_postal_code", "ship_city")}
            dl = d.get("delivery")   # code de livraison : seulement ici, pour le client (e-mail + référence vérifiés)
            out["delivery"] = {k: dl.get(k) for k in ("status", "courier_name", "code", "assigned_at", "closed_at")} if dl else None
            return out
    raise ApiError(404, "NOT_FOUND", "Aucune commande ne correspond à cet e-mail et cette référence")
