"""Appels HTTP à l'API de requête de Loki (/loki/api/v1/query_range, /query, /label/service/values).

Entrées : client httpx.AsyncClient (app.state.loki, base LOKI_URL, délai 5 s, créé par le lifespan de main.py), chemin, paramètres.
Sortie : corps JSON de Loki ; panne réseau ou code différent de 200 > ApiError 502 LOG_BACKEND_ERROR (format d'erreur commun).
"""
import httpx
from watchstore_common.errors import ApiError


async def get(loki: httpx.AsyncClient, path: str, params: dict | None = None) -> dict:
    """Appel à Loki : panne réseau ou code différent de 200 > 502 LOG_BACKEND_ERROR (format d'erreur commun)."""
    try:
        r = await loki.get(path, params=params)
    except httpx.HTTPError:
        r = None
    if r is None or r.status_code != 200:
        raise ApiError(502, "LOG_BACKEND_ERROR", "Le stockage des logs ne répond pas correctement")
    return r.json()
