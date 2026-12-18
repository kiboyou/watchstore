"""Client HTTP vers Stripe (mode test) : création et confirmation d'un PaymentIntent côté serveur.

Entrées : Settings.stripe_secret_key ; corps du paiement (amount_cents, currency?, stripe_payment_method, order_id) et
  Idempotency-Key, transmise telle quelle à Stripe (jamais deux débits).
Sorties : httpx.AsyncClient (ou None sans clé Stripe) rangé dans app.state.stripe ; (raison du refus ou None,
  id du PaymentIntent, empreinte de la carte) ; ApiError 503 PAYMENT_PROVIDER_UNAVAILABLE si Stripe est injoignable.
"""
import httpx
from watchstore_common.errors import ApiError

from ..core.config import Settings
from ..services.payment_rules import stripe_outcome

STRIPE_API = "https://api.stripe.com/v1"


def create_stripe_client(settings: Settings) -> httpx.AsyncClient | None:
    return httpx.AsyncClient(base_url=STRIPE_API, timeout=httpx.Timeout(8.0, connect=3.0),
                             auth=(settings.stripe_secret_key, "")) if settings.stripe_secret_key else None


async def charge_stripe(stripe: httpx.AsyncClient, body: dict, idempotency_key: str) -> tuple[str | None, str | None, str | None]:
    form = {"amount": body["amount_cents"], "currency": body.get("currency", "EUR").lower(), "payment_method": body["stripe_payment_method"],
            "confirm": "true", "automatic_payment_methods[enabled]": "true", "automatic_payment_methods[allow_redirects]": "never",
            "metadata[order_id]": body["order_id"], "expand[]": "latest_charge"}
    try:
        r = await stripe.post("/payment_intents", data=form, headers={"Idempotency-Key": idempotency_key})
    except httpx.HTTPError:
        raise ApiError(503, "PAYMENT_PROVIDER_UNAVAILABLE", "Stripe injoignable, rien n'a été débité", {"Retry-After": "5"}) from None
    return stripe_outcome(r.status_code, r.json())
