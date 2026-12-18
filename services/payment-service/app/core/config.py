"""Configuration du service Paiement (pydantic-settings : chaque champ est lu dans la variable d'environnement de même nom).

Entrées : PAYMENT_LIMIT_CENTS (seuil de la simulation), STRIPE_SECRET_KEY (sk_test_..., vide = simulation seule) ;
  DATABASE_URL, JWT_PUBLIC_KEY_PATH, OTLP_ENDPOINT, LOG_LEVEL viennent de BaseServiceSettings (libs/python/watchstore_common).
Sorties : settings, instance unique lue au démarrage par main.py, core/database.py, clients/stripe_client.py et
  services/payment_rules.py.
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "payments"
    payment_limit_cents: int = 500000
    stripe_secret_key: str = ""


settings = Settings()
