"""Logique métier de l'encaissement et des lectures de paiements.

Entrées : pool asyncpg (app.state.pool), client Stripe ou None (app.state.stripe), corps de POST /v1/payments,
  Idempotency-Key (pay-<order_id> posée par la Saga d'Orders).
Sorties : (code HTTP, corps) : 201 captured, 402 refused, 200 sur rejeu d'un paiement capturé ; liste ou détail Payment ;
  ApiError 422 VALIDATION_FAILED, 404 NOT_FOUND, 503 PAYMENT_PROVIDER_UNAVAILABLE.
Règles : corps validé contre ChargeRequest (contrat) ; Stripe seulement si une clé est configurée ET qu'un
  stripe_payment_method est fourni, sinon simulation (payment_rules.decide) ; un seul paiement par Idempotency-Key,
  une requête concurrente reçoit le résultat déjà enregistré (200 ou 402) ; outbox dans la même transaction.
"""
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from watchstore_common.errors import ApiError

from ..clients.stripe_client import charge_stripe
from ..repositories import payment_repository as repo
from ..schemas.contract_models import ChargeRequest
from .payment_rules import decide


def validate_charge(body: dict) -> None:
    """Corps de POST /v1/payments contrôlé contre ChargeRequest (contrat) : 422 au format d'erreur commun, jamais une 500."""
    try:
        ChargeRequest.model_validate(body)
    except ValidationError as exc:
        err = exc.errors()[0]
        field = ".".join(str(x) for x in err["loc"]) or "corps"
        what = "manquant" if err["type"] == "missing" else "invalide"
        raise ApiError(422, "VALIDATION_FAILED", f"Champ {field} {what}") from None


def _replay(prev) -> tuple[int, dict]:
    return (200 if prev["status"] != "refused" else 402), jsonable_encoder(dict(prev))


async def charge(pool, stripe, body: dict, idempotency_key: str) -> tuple[int, dict]:
    validate_charge(body)
    async with pool.acquire() as conn:
        prev = await repo.find_by_key(conn, idempotency_key)
        if prev:   # idempotence : même clé, même résultat, aucun second appel au prestataire
            return _replay(prev)
    fingerprint = body.get("card_fingerprint")
    if stripe and body.get("stripe_payment_method"):
        provider = "stripe"
        reason, provider_ref, stripe_fp = await charge_stripe(stripe, body, idempotency_key)
        fingerprint = stripe_fp or fingerprint
    else:
        provider, provider_ref = "simulation", None
        reason = decide(body["amount_cents"], body.get("card_last4"))
    status = "refused" if reason else "captured"
    async with pool.acquire() as conn, conn.transaction():
        pay = await repo.insert_payment(conn, order_id=body["order_id"], idem_key=idempotency_key, amount_cents=body["amount_cents"],
                                        method=body["method"], status=status, reason=reason, card_last4=body.get("card_last4"),
                                        customer_id=body.get("customer_id"), fingerprint=fingerprint, provider=provider, provider_ref=provider_ref)
        if pay is None:   # requête concurrente avec la même clé : on renvoie le résultat déjà enregistré
            return _replay(await repo.find_by_key(conn, idempotency_key))
        await repo.write_event(conn, body["order_id"], "payment_refused" if reason else "payment_captured",
                               {"order_id": body["order_id"], "amount_cents": body["amount_cents"], "reason": reason,
                                "customer_id": body.get("customer_id"), "card_fingerprint": fingerprint,
                                "method": body["method"], "provider": provider})
    return (402 if reason else 201), {"payment_id": str(pay["payment_id"]), "order_id": body["order_id"], "status": status,
                                      "refusal_reason": reason, "provider": provider}


async def payments_of_order(pool, order_id: UUID) -> dict:
    rows = await repo.by_order(pool, order_id)
    return {"items": jsonable_encoder([dict(r) for r in rows])}


async def get_payment(pool, payment_id: UUID) -> dict:
    row = await repo.by_id(pool, payment_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Paiement inconnu")
    return jsonable_encoder(dict(row))
