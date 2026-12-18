"""Configuration du service Auth, lue dans les variables d'environnement (pydantic-settings, voir services/auth-service/compose.yaml).

Hérite de BaseServiceSettings (libs/python/watchstore_common/app_factory.py) : SERVICE_NAME, DATABASE_URL, OTLP_ENDPOINT,
JWT_PUBLIC_KEY_PATH, LOG_LEVEL. Ajoute : REDIS_URL (compteur de tentatives), JWT_PRIVATE_KEY_PATH (clé privée RS256, montée
uniquement dans ce conteneur), JWT_KEY_ID (en-tête kid), JWT_ACCESS_TTL_SECONDS (900 s imposé par le sujet),
REFRESH_TTL_SECONDS (24 h), LOGIN_MAX_ATTEMPTS / LOGIN_WINDOW_SECONDS (5 tentatives par minute et par email + IP).
Instance unique `settings`, lue par main.py (lifespan) et services/auth_service.py (durée des refresh tokens).
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "auth"
    redis_url: str = "redis://redis:6379/0"
    jwt_private_key_path: str = "/run/secrets/jwt_private.pem"
    jwt_key_id: str = "watchstore-key-1"
    jwt_access_ttl_seconds: int = 900          # 15 minutes, imposé par le sujet
    refresh_ttl_seconds: int = 86400
    login_max_attempts: int = 5                # par email + IP et par fenêtre, valeur de départ
    login_window_seconds: int = 60


settings = Settings()
