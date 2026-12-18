"""Service Paiement (Python / FastAPI). Contrat : contracts/openapi/payments.v1.yaml.
Ce module crée l'application, ouvre le pool et le client Stripe (lifespan) et inclut routers/payments.py ;
la logique est dans services/, le SQL dans repositories/, l'appel Stripe dans clients/.

Deux prestataires :
- simulation (par défaut) : refus si montant > PAYMENT_LIMIT_CENTS, ou si la carte se termine par 0000 (démo) ;
- Stripe en mode test, si STRIPE_SECRET_KEY (sk_test_...) est défini ET que la boutique envoie un payment method
  Stripe (pm_...) : PaymentIntent confirmé côté serveur, avec la même Idempotency-Key (jamais deux débits).

Entrées : POST /v1/payments (Idempotency-Key pay-<order_id> posée par la Saga d'Orders ; corps order_id, amount_cents,
  method, card_last4?, customer_id?, card_fingerprint?, stripe_payment_method?), GET /v1/payments?order_id=
  (réconciliation d'Orders) et GET /v1/payments/{id} ; rôles admin ou service_account avec le scope payments:charge.
Sorties : 201 captured, 402 refused (+ refusal_reason, ex. CARD_DECLINED_TEST, AMOUNT_OVER_LIMIT, INSUFFICIENT_FUNDS,
  AUTHENTICATION_REQUIRED), 200 sur rejeu d'un paiement capturé, 503 PAYMENT_PROVIDER_UNAVAILABLE si Stripe est
  injoignable ; champ provider (simulation | stripe) ; table payments.payments (customer_id, card_fingerprint,
  provider, provider_ref) et outbox payment_captured / payment_refused publiée par Debezium dans watchstore.payments.v1.
L'événement porte le client, l'empreinte de la carte et le montant : c'est ce que lit la détection de fraude
(streaming, FraudDetectionJob), en plus des jobs KPI, pic de refus et pic de commandes.
Règles : corps de POST validé contre ChargeRequest (généré du contrat) : champ manquant ou invalide -> 422
  VALIDATION_FAILED au format {code, message, trace_id} ; un seul paiement par Idempotency-Key (INSERT ... ON CONFLICT
  (idem_key) DO NOTHING : une requête concurrente reçoit le résultat déjà enregistré, 200 ou 402) ; card_last4, idem_key,
  empreinte et provider_ref ne sont jamais renvoyés.
"""
from contextlib import asynccontextmanager

from watchstore_common.app_factory import create_app

from .clients.stripe_client import create_stripe_client
from .core.config import settings
from .core.database import create_pool
from .routers import payments

app = create_app(settings, title="WatchStore Payments API")


@asynccontextmanager
async def lifespan(_):
    app.state.pool = await create_pool(settings)
    app.state.stripe = create_stripe_client(settings)
    yield
    if app.state.stripe:
        await app.state.stripe.aclose()
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(payments.router)
