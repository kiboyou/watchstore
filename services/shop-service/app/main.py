"""Boutique en ligne (site marchand) : API publique du navigateur, servie sous /api par le front storefront.

Le navigateur ne détient aucun jeton de la plateforme : ce service appelle les API internes avec le compte
technique svc-web (orders:create, fraud:read), dont la clé reste côté serveur.

- Catalogue : lecture GraphQL (produits actifs seulement), disponibilité lue au Stock.
- Commande : invité (e-mail seul) ou client connecté ; le client est retrouvé ou créé par son e-mail, donc un
  compte créé plus tard retrouve tout l'historique. La Saga de Commandes fait prix, réservation et paiement.
- Paiement jamais rejoué : la clé d'idempotence vient du navigateur (une par tentative de paiement) ; un double
  clic ou un rechargement renvoie la même commande, sans second débit (Commandes et Paiement la respectent).
- Fraude : avant de payer, l'état du client est lu au Dashboard (alertes du job Spark Streaming fraud_detection) ;
  un client bloqué est refusé sans appel à la Saga. Limite de débit par adresse IP et par e-mail en plus.
- Comptes clients facultatifs, séparés des comptes de la console : mot de passe scrypt, session en cookie HttpOnly.

Entrées : requêtes HTTP du navigateur sous /api (relayées par Nginx du conteneur storefront, en-tête X-Real-IP) :
  GET /api/config, GET /api/products, GET /api/products/{id}, POST /api/checkout, GET /api/orders/lookup,
  POST /api/account/register|login|logout, GET /api/account/me, GET /api/account/orders ; cookie ws_session.
Sorties : JSON ; erreurs {code, message, trace_id} via ApiError (401, 402 PAYMENT_REFUSED, 403 PAYMENT_BLOCKED, 404, 409,
429, 502, 503 DEPENDENCY_UNAVAILABLE).
Appels sortants (ResilientClient : retry, disjoncteur, bulkhead ; jeton svc-web obtenu auprès d'Auth /v1/auth/token) :
  Catalog POST /v1/catalog/graphql (products, productsByIds), Inventory GET /v1/inventory/{id},
  Orders GET/POST /v1/customers, POST /v1/orders (Idempotency-Key web-<checkout_id>), GET /v1/orders, GET /v1/orders/{id},
  Dashboard GET /v1/fraud/customers/{id}.
Données propres : PostgreSQL schéma shop (rôle svc_shop) : tables accounts et sessions (data/databases/postgres/sql/11_shop.sql).
Aucun événement Kafka produit ; la limite de débit (deque en mémoire, clés inactives depuis 10 min purgées chaque minute)
est propre à chaque réplica. Suivi et historique : toutes les commandes du client (pages de 100 d'Orders suivies par
next_cursor, 5 000 au plus). Contrat : contracts/openapi/shop.v1.yaml (modèles générés app/schemas/contract_models.py,
non importés).
Ce module ne fait que créer l'application, ouvrir les ressources (lifespan) et inclure les routers : routes dans routers/,
règles dans services/, appels sortants dans clients/, SQL dans repositories/, limite de débit et scrypt dans security/.
"""
from contextlib import asynccontextmanager

import asyncpg
from watchstore_common.app_factory import create_app
from watchstore_common.resilience import ResilientClient
from watchstore_common.service_token import ServiceTokenProvider

from .core.config import settings
from .routers import account, catalog, checkout

app = create_app(settings, title="WatchStore Shop API")


@asynccontextmanager
async def lifespan(_):
    tokens = ServiceTokenProvider(settings.auth_url, settings.svc_client_id, settings.svc_api_key)
    common = dict(connect_timeout=0.5, read_timeout=8.0, max_retries=1, failure_threshold=5, reset_timeout_s=15.0,
                  max_concurrency=40, token_provider=tokens)
    app.state.pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    app.state.orders = ResilientClient("orders", settings.orders_url, **common)
    app.state.catalog = ResilientClient("catalog", settings.catalog_url, **common)
    app.state.inventory = ResilientClient("inventory", settings.inventory_url, **common)
    app.state.dashboard = ResilientClient("dashboard", settings.dashboard_url, **common)
    yield
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(catalog.router)
app.include_router(account.router)
app.include_router(checkout.router)
