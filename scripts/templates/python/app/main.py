"""Point d'entrée du service __NAME__ : assemble les couches (core, routers). À compléter par le vrai code.

Il respecte déjà les conventions du dépôt, pour que la pile démarre dès le premier jour :
/healthz, /metrics, et logs JSON au format contracts/logs/ sur la sortie standard.

Copié par make new-service (scripts/new-service.sh) depuis scripts/templates/python/app/ ; lancé par le Dockerfile
du service (uvicorn app.main:app, port 8000). Entrées : SERVICE_NAME, LOG_LEVEL. Sorties : GET /healthz
(app/routers/health.py), GET /metrics (Prometheus, label prometheus.scrape du compose.yaml), log « service_started ».
"""
from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.core.logging import SERVICE, setup_logging
from app.routers import health

logger = setup_logging()

app = FastAPI(title=f"WatchStore {SERVICE}")
Instrumentator(excluded_handlers=["/healthz", "/metrics"]).instrument(app).expose(app, include_in_schema=False)
app.include_router(health.router)

logger.info("service_started")
