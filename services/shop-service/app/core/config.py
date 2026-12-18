"""Configuration de la boutique, lue dans les variables d'environnement (pydantic-settings, voir services/shop-service/compose.yaml).

Hérite de BaseServiceSettings (libs/python/watchstore_common/app_factory.py) : SERVICE_NAME, DATABASE_URL (rôle svc_shop),
OTLP_ENDPOINT, JWT_PUBLIC_KEY_PATH, LOG_LEVEL. Ajoute : AUTH_URL, ORDERS_URL, CATALOG_URL, INVENTORY_URL, DASHBOARD_URL
(services internes), SVC_CLIENT_ID / SVC_API_KEY (compte technique svc-web), STRIPE_PUBLISHABLE_KEY (vide = paiement
simulé), SESSION_DAYS, COOKIE_SECURE, CHECKOUT_PER_IP_PER_10MIN et CHECKOUT_PER_EMAIL_PER_10MIN (limite de débit).
Sortie : instance unique `settings`, lue par main.py (lifespan), services/ et security/rate_limit.py.
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "shop"
    auth_url: str = "http://auth:8000"
    orders_url: str = "http://orders:8000"
    catalog_url: str = "http://catalog:8000"
    inventory_url: str = "http://inventory:8000"
    dashboard_url: str = "http://dashboard:8000"
    svc_client_id: str = "svc-web"
    svc_api_key: str = ""
    stripe_publishable_key: str = ""     # pk_test_... ; vide = paiement simulé
    session_days: int = 30
    cookie_secure: bool = False          # True derrière HTTPS
    checkout_per_ip_per_10min: int = 20
    checkout_per_email_per_10min: int = 8


settings = Settings()
