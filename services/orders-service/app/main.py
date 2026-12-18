"""Service Commandes (Python / FastAPI). Contrat : contracts/openapi/orders.v1.yaml.

Rôle : point d'entrée HTTP (app.main:app, port 8000) : crée l'application, ouvre le pool et la Saga (lifespan), inclut
  les routers (routers/orders.py, routers/customers.py) ; routes POST/GET /v1/orders, GET /v1/orders/{id},
  PATCH /v1/orders/{id}/status, POST /v1/customers, GET /v1/customers?email= (recherche d'un client par e-mail),
  GET /v1/order-lines/exists. GET /v1/orders accepte customer_id (historique complet d'un client, sans borne de 30 jours)
  et cursor (pagination par clé created_at + order_id ; next_cursor opaque, null sur la dernière page, 422 INVALID_CURSOR).
Entrées : requêtes routées par Traefik, ou appels directs de svc-catalog et de la boutique (services/shop-service, compte svc-web) ; JWT RS256 revérifié ici par require_role
  (rôle + scope des comptes techniques) ; en-tête Idempotency-Key (8 à 64 caractères) obligatoire sur POST /v1/orders.
Sorties : réponses JSON du contrat (Order, OrderSummary, erreurs {code, message, trace_id}) ; en-tête
  Idempotent-Replayed: true quand la réponse est un rejeu figé.
Interactions : PostgreSQL schéma orders (pool asyncpg, via repositories/) ; Saga (services/saga.py) vers catalog, inventory et
  payments par ResilientClient (clients/service_clients.py) avec le jeton du compte svc-orders (ServiceTokenProvider -> Auth) ; tâche de fond
  orders_reconcile (watchstore_common.periodic, ADR-012).
Règles : changement manuel de statut réservé à admin et logistics, annulation avec motif obligatoire (422 REASON_REQUIRED),
  journal d'audit (category=audit) pour chaque changement accepté ou refusé.
"""
import logging
from contextlib import asynccontextmanager

from watchstore_common.app_factory import create_app
from watchstore_common.periodic import start_periodic, stop_periodic

from .clients.service_clients import build_clients
from .core.config import Settings
from .core.database import create_pool
from .routers import customers, deliveries, orders
from .services.saga import OrderSaga

logger = logging.getLogger("orders")
settings = Settings()
app = create_app(settings, title="WatchStore Orders API")


@asynccontextmanager
async def lifespan(_):
    app.state.pool = await create_pool(settings)
    app.state.saga = OrderSaga(app.state.pool, *build_clients(settings))
    # Réconciliation (ADR-012) : reprend les commandes restées pending
    reconciler = start_periodic("orders_reconcile", settings.reconcile_interval_s,
                                lambda: app.state.saga.reconcile_pending(settings.reconcile_pending_after_s, settings.reconcile_batch_size),
                                logger)
    yield
    await stop_periodic(reconciler)
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(orders.router)
app.include_router(deliveries.router)
app.include_router(customers.router)
