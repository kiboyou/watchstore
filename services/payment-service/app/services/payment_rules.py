"""Règles pures du paiement, testées unitairement sans base ni HTTP.

Entrées : montant et 4 derniers chiffres de la carte (simulation) ; code HTTP et corps JSON d'une réponse Stripe.
Sorties : raison du refus (CARD_DECLINED_TEST, AMOUNT_OVER_LIMIT, decline_code Stripe en majuscules,
  AUTHENTICATION_REQUIRED...) ou None si accepté ; pour Stripe aussi l'id du PaymentIntent et l'empreinte de la carte.
Règles : carte 0000 refusée en priorité ; seuil PAYMENT_LIMIT_CENTS (Settings) ; 3-D Secure refusé proprement.
"""
from ..core.config import settings


def decide(amount_cents: int, card_last4: str | None) -> str | None:
    """Règle pure de la simulation, testée unitairement. Renvoie la raison du refus, ou None si accepté."""
    if card_last4 == "0000":
        return "CARD_DECLINED_TEST"
    if amount_cents > settings.payment_limit_cents:
        return "AMOUNT_OVER_LIMIT"
    return None


def stripe_outcome(status_code: int, body: dict) -> tuple[str | None, str | None, str | None]:
    """Réponse Stripe -> (raison du refus ou None, id du PaymentIntent, empreinte de la carte). Pure, testée."""
    if status_code >= 400:
        err = body.get("error", {})
        pi = err.get("payment_intent") or {}
        reason = (err.get("decline_code") or err.get("code") or "STRIPE_ERROR").upper()
        return reason, pi.get("id"), _fingerprint(pi)
    if body.get("status") == "succeeded":
        return None, body.get("id"), _fingerprint(body)
    # requires_action (3-D Secure) : pas d'interface pour l'authentifier depuis le serveur, on refuse proprement
    return "AUTHENTICATION_REQUIRED" if body.get("status") == "requires_action" else body.get("status", "UNKNOWN").upper(), body.get("id"), _fingerprint(body)


def _fingerprint(pi: dict) -> str | None:
    charge = pi.get("latest_charge")
    return ((charge or {}).get("payment_method_details") or {}).get("card", {}).get("fingerprint") if isinstance(charge, dict) else None
