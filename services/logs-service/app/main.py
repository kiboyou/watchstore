"""Service Logs (Python / FastAPI) : point d'accès unique aux logs de TOUT le système (ADR-020).

Collecte : Fluent Bit lit la sortie de chaque conteneur (Python, PHP, Java, bases, Kafka...),
normalise au format commun et masque les données sensibles, puis écrit dans Loki.
Ce service : recherche filtrée et sûre, vue par trace (une requête suivie à travers les langages),
statistiques d'erreurs, journal d'audit chaîné. Réservé au rôle admin.
Contrat : contracts/openapi/logs.v1.yaml.

Entrées : GET /v1/logs/search, /v1/logs/trace/{trace_id}, /v1/logs/stats, /v1/logs/services, /v1/audit, /v1/audit/verify.
Sorties : lignes Loki masquées (security/masking.py), statistiques, entrées d'audit, résultat de vérification de la chaîne.
Interagit avec : Loki (HTTP, /loki/api/v1/query_range, /query, /label/service/values), PostgreSQL (audit.events, rôle
svc_logs), Kafka (tâche de fond clients/audit_consumer.run lancée dans le lifespan). Règles : période de 24 h au plus (422 INVALID_RANGE),
500 lignes au plus, filtres validés un par un (422 INVALID_FILTER), Loki injoignable ou en erreur (search, trace, stats,
services) > 502 LOG_BACKEND_ERROR. jaeger_url (vue par trace) part de JAEGER_URL (compose : http://localhost:${JAEGER_PORT}).
Ce module ne fait que créer l'application, ouvrir les ressources (lifespan) et inclure les routers : routes dans routers/,
règles dans services/, Loki et Kafka dans clients/, SQL dans repositories/.
"""
import asyncio
from contextlib import asynccontextmanager

import asyncpg
import httpx
from watchstore_common.app_factory import create_app

from .clients import audit_consumer
from .core.config import settings
from .routers import audit, logs

app = create_app(settings, title="WatchStore Logs API")


@asynccontextmanager
async def lifespan(_):
    app.state.pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    app.state.loki = httpx.AsyncClient(base_url=settings.loki_url, timeout=5.0)
    task = asyncio.create_task(audit_consumer.run(app.state.pool, settings.kafka_bootstrap, settings.audit_topic))
    yield
    task.cancel()
    await app.state.loki.aclose()
    await app.state.pool.close()

app.router.lifespan_context = lifespan
app.include_router(logs.router)
app.include_router(audit.router)
