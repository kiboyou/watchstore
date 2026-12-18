"""Jeton court du compte technique (service_account), obtenu auprès d'Auth et mis en cache.

ServiceTokenProvider(auth_url, client_id, api_key) est un appelable asynchrone : POST {auth_url}/v1/auth/token avec
{client_id, api_key} (appel direct à http://auth:8000, sans passer par Traefik), puis renvoie le même jeton jusqu'à
margin_s (60 s) avant son expiration. Auth injoignable, en erreur HTTP (dont 401 : clé refusée) ou réponse illisible :
ApiError 503 DEPENDENCY_UNAVAILABLE au format d'erreur commun (Retry-After 5 s), jamais une exception httpx brute ;
l'ancien jeton n'est pas réutilisé. Cache en mémoire du processus.
Utilisé comme token_provider de resilience.ResilientClient par orders (compte svc-orders) et shop (compte svc-web).
"""
import time

import httpx

from .errors import ApiError


class ServiceTokenProvider:
    def __init__(self, auth_url: str, client_id: str, api_key: str, margin_s: int = 60):
        self.auth_url, self.client_id, self.api_key, self.margin = auth_url, client_id, api_key, margin_s
        self._token, self._exp = None, 0.0

    async def __call__(self) -> str:
        if not self._token or time.time() > self._exp - self.margin:
            try:
                async with httpx.AsyncClient(timeout=3.0) as c:
                    r = await c.post(f"{self.auth_url}/v1/auth/token", json={"client_id": self.client_id, "api_key": self.api_key})
                    r.raise_for_status()
                    data = r.json()
                token, exp = data["access_token"], time.time() + data["expires_in"]
            except (httpx.HTTPError, ValueError, KeyError):
                raise ApiError(503, "DEPENDENCY_UNAVAILABLE", f"auth indisponible : jeton du compte {self.client_id} non obtenu",
                               headers={"Retry-After": "5"}) from None
            self._token, self._exp = token, exp
        return self._token
