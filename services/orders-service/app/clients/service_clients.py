"""Clients HTTP vers les services appelés par la Saga : Catalogue, Stock (inventory) et Paiement (payments).

Entrées : Settings (URL des services, compte svc-orders, réglages de résilience ADR-012).
Sorties : trois ResilientClient (watchstore_common.resilience : timeouts, nouvelles tentatives, disjoncteur, bulkhead)
  qui présentent le jeton du compte svc-orders obtenu auprès d'Auth (ServiceTokenProvider).
"""
from watchstore_common.resilience import ResilientClient
from watchstore_common.service_token import ServiceTokenProvider

from ..core.config import Settings


def build_clients(settings: Settings) -> tuple[ResilientClient, ResilientClient, ResilientClient]:
    """Renvoie (catalog, inventory, payments)."""
    tokens = ServiceTokenProvider(settings.auth_url, settings.svc_client_id, settings.svc_api_key)
    common = dict(connect_timeout=settings.connect_timeout_s, read_timeout=settings.read_timeout_s,
                  max_retries=settings.max_retries, failure_threshold=settings.breaker_failure_threshold,
                  reset_timeout_s=settings.breaker_reset_timeout_s, max_concurrency=settings.bulkhead_max_concurrency,
                  token_provider=tokens)
    return (ResilientClient("catalog", settings.catalog_url, **common),
            ResilientClient("inventory", settings.inventory_url, **common),
            ResilientClient("payments", settings.payments_url, **common))
