"""Service Stock (Python / FastAPI). Contrat : contracts/openapi/inventory.v1.yaml.
Réservation tout ou rien, release et confirm idempotents, outbox dans la même transaction.
Tâche de fond : les réservations actives dépassant expires_at sont libérées (statut expired, ADR-012).
Ce module crée l'application, ouvre le pool et la tâche de fond (lifespan) et inclut les routers
(routers/reservations.py, routers/inventory.py) ; la logique est dans services/, le SQL dans repositories/.

Entrées : HTTP via Traefik (/v1/inventory, /v1/warehouses, /v1/reservations) ou appels directs de svc-orders (réservations)
  et svc-catalog (GET/PUT /v1/inventory/{id}) ; JWT revérifié par require_role (scopes inventory:reserve, inventory:init).
Sorties : JSON (réservations, niveaux de stock, entrepôts avec fill_pct) ; lignes des tables inventory.stock_levels,
  reservations, reservation_lines, stock_movements ; outbox stock_reserved, stock_released, stock_shipped,
  stock_changed (clé warehouse_id) publiée par Debezium dans watchstore.inventory.v1 (lu par Spark Streaming et le lake).
Règles : un entrepôt par ligne (celui qui a le plus de disponible), fonction SQL reserve_line() qui refuse si
  on_hand - reserved < quantité ; Idempotency-Key unique par réservation (reservations.idem_key) : deux requêtes
  simultanées avec la même clé donnent une seule réservation, la seconde reçoit 200 et la réservation existante.
Lectures de stock (vue stock_available) : product_id, warehouse_id, on_hand, reserved, available, reorder_threshold,
  version (schéma StockLevel du contrat).
"""
import logging
from contextlib import asynccontextmanager

from watchstore_common.app_factory import create_app
from watchstore_common.periodic import start_periodic, stop_periodic

from .core.config import Settings
from .core.database import create_pool
from .routers import inventory, reservations
from .services import reservation_service

logger = logging.getLogger("inventory")
settings = Settings()
app = create_app(settings, title="WatchStore Inventory API")


async def expire_reservations() -> int:
    """Un passage de la tâche de fond reservations_expire (voir services/reservation_service.py)."""
    return await reservation_service.expire_reservations(app.state.pool, settings.reservation_sweep_batch_size)


@asynccontextmanager
async def lifespan(_):
    app.state.pool = await create_pool(settings)
    sweeper = start_periodic("reservations_expire", settings.reservation_sweep_interval_s, expire_reservations, logger)
    yield
    await stop_periodic(sweeper)
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(reservations.router)
app.include_router(inventory.router)
