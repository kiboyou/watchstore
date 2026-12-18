"""Configuration du service Stock (pydantic-settings : chaque champ est lu dans la variable d'environnement de même nom).

Entrées : RESERVATION_SWEEP_INTERVAL_S, RESERVATION_SWEEP_BATCH_SIZE ; DATABASE_URL, JWT_PUBLIC_KEY_PATH, OTLP_ENDPOINT,
  LOG_LEVEL viennent de BaseServiceSettings (libs/python/watchstore_common).
Sorties : l'objet Settings utilisé par main.py (pool, tâche de libération des réservations expirées).
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "inventory"
    # Libération des réservations expirées : intervalle en secondes (0 = désactivée), taille d'un lot
    reservation_sweep_interval_s: float = 60.0
    reservation_sweep_batch_size: int = 100
