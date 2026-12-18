"""Service Dashboard (Python / FastAPI). Lit ce que Spark Structured Streaming a calculé (schéma analytics) : il n'écrit rien.
Contrat : contracts/openapi/dashboard.v1.yaml.

Ce module crée l'application, ouvre le pool PostgreSQL (lifespan) et inclut les routers ; la logique est dans services/,
le SQL dans repositories/, les appels HTTP sortants dans clients/, la configuration dans core/.
Entrées : GET /v1/dashboard/{summary, orders-hourly, alerts, alerts/stream} (routers/dashboard.py),
/v1/logistics/warehouses/fill-rate (routers/logistics.py), /v1/platform/{health, pipeline} (routers/platform.py, admin),
/v1/fraud/customers/{customer_id} (routers/fraud.py ; admin, ou service_account avec le scope fraud:read).
Lit : analytics.kpi_windows, analytics.alerts, analytics.warehouse_fill (rôle svc_analytics) ; Prometheus ; API REST de
Kafka Connect ; /status du driver Spark Structured Streaming ; data/cron/ofelia.ini.
"""
from contextlib import asynccontextmanager

from watchstore_common.app_factory import create_app

from .core.config import settings
from .core.database import create_pool
from .routers import dashboard, fraud, logistics, platform

app = create_app(settings, title="WatchStore Dashboard API")


@asynccontextmanager
async def lifespan(_):
    app.state.pool = await create_pool(settings)
    yield
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(dashboard.router)
app.include_router(logistics.router)
app.include_router(fraud.router)
app.include_router(platform.router)

__all__ = ["app", "settings"]
