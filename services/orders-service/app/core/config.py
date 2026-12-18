"""Configuration du service Commandes (pydantic-settings : chaque champ est lu dans la variable d'environnement de même nom).

Entrées : variables posées par services/orders-service/compose.yaml depuis .env : CATALOG_URL, INVENTORY_URL, PAYMENTS_URL, AUTH_URL,
  SVC_CLIENT_ID, SVC_API_KEY, RECONCILE_INTERVAL_S, RECONCILE_PENDING_AFTER_S, RECONCILE_BATCH_SIZE ; DATABASE_URL,
  JWT_PUBLIC_KEY_PATH, OTLP_ENDPOINT, LOG_LEVEL viennent de BaseServiceSettings (libs/python/watchstore_common).
Sorties : l'objet Settings utilisé par main.py (tâche de réconciliation), core/database.py et clients/service_clients.py
  (trois ResilientClient, ServiceTokenProvider).
Règles (ADR-012) : timeouts 0,5 s / 2 s, 2 nouvelles tentatives, disjoncteur ouvert après 5 échecs pendant 15 s,
  bulkhead de 20 appels simultanés par service appelé ; reconcile_pending_after_s doit dépasser la durée maximale
  d'une Saga et rester inférieur au TTL de 15 min des réservations du Stock.
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "orders"
    catalog_url: str = "http://catalog:8000"
    inventory_url: str = "http://inventory:8000"
    payments_url: str = "http://payments:8000"
    auth_url: str = "http://auth:8000"
    svc_client_id: str = "svc-orders"
    svc_api_key: str = ""
    # Résilience : valeurs de départ, ajustées après mesure (ADR-012)
    connect_timeout_s: float = 0.5
    read_timeout_s: float = 2.0
    max_retries: int = 2
    breaker_failure_threshold: int = 5
    breaker_reset_timeout_s: float = 15.0
    bulkhead_max_concurrency: int = 20
    # Réconciliation (ADR-012) : intervalle en secondes (0 = désactivée) ; âge minimal d'une commande pending
    # (au-delà de la durée maximale d'une Saga, en deçà du TTL de 15 min des réservations).
    reconcile_interval_s: float = 60.0
    reconcile_pending_after_s: float = 120.0
    reconcile_batch_size: int = 50
