"""Configuration du service Logs, lue dans les variables d'environnement (pydantic-settings, voir services/logs-service/compose.yaml).

Hérite de BaseServiceSettings (libs/python/watchstore_common/app_factory.py) : SERVICE_NAME, DATABASE_URL (rôle svc_logs),
OTLP_ENDPOINT, JWT_PUBLIC_KEY_PATH, LOG_LEVEL. Ajoute : LOKI_URL (API de requête Loki), KAFKA_BOOTSTRAP et AUDIT_TOPIC
(watchstore.audit.v1, alimenté par Fluent Bit), MAX_RANGE_HOURS (24 h au plus par recherche, protège Loki),
MAX_LINES (500 lignes au plus par réponse), JAEGER_URL (adresse de l'interface Jaeger vue du navigateur, pour le lien
jaeger_url de la vue par trace ; compose : http://localhost:${JAEGER_PORT}).
Instance unique `settings`, lue par main.py (lifespan) et services/log_search_service.py.
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "logs"
    loki_url: str = "http://loki:3100"
    kafka_bootstrap: str = "kafka:9092"
    audit_topic: str = "watchstore.audit.v1"
    max_range_hours: int = 24          # une recherche ne couvre jamais plus d'une journée (protège Loki)
    max_lines: int = 500
    jaeger_url: str = "http://localhost:16686"   # lien affiché au navigateur : port publié JAEGER_PORT


settings = Settings()
