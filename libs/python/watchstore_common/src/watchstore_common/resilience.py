"""Client HTTP résilient (ADR-012) : timeout, retry, circuit breaker et bulkhead par service appelé.

Les seuils viennent de la configuration du service, jamais du code, et sont ajustés après mesure.

ResilientClient.request(method, url, idempotent=...) : jeton de compte technique ajouté si token_provider est fourni ;
retry (max_retries) uniquement si idempotent=True, sur erreur réseau ou 5xx, attente exponentielle avec gigue ;
un 4xx est renvoyé tel quel et compte comme un succès pour le disjoncteur. CircuitBreaker : ouvert après failure_threshold
échecs consécutifs, demi-ouvert après reset_timeout_s ; ouvert ou épuisé > ApiError 503 DEPENDENCY_UNAVAILABLE + Retry-After.
Métriques Prometheus : circuit_breaker_state{target} (0, 1, 2), outbound_calls_total{target,outcome}. État en mémoire du
processus. Utilisé par orders (catalog, inventory, payments) et shop (orders, catalog, inventory, dashboard). Équivalent PHP : libs/php/watchstore-common/src/ResilientClient.php.
"""
import asyncio
import random
import time
from enum import Enum

import httpx
from prometheus_client import Counter, Gauge

from .errors import ApiError

BREAKER_STATE = Gauge("circuit_breaker_state", "0=closed 1=half_open 2=open", ["target"])
CALLS = Counter("outbound_calls_total", "Appels sortants", ["target", "outcome"])


class State(Enum):
    CLOSED = 0
    HALF_OPEN = 1
    OPEN = 2


class CircuitBreaker:
    def __init__(self, target: str, failure_threshold: int, reset_timeout_s: float):
        self.target, self.threshold, self.reset_timeout = target, failure_threshold, reset_timeout_s
        self.state, self.failures, self.opened_at = State.CLOSED, 0, 0.0
        BREAKER_STATE.labels(target).set(0)

    def before_call(self) -> None:
        if self.state is State.OPEN:
            if time.monotonic() - self.opened_at >= self.reset_timeout:
                self._set(State.HALF_OPEN)          # une requête d'essai passe
            else:
                CALLS.labels(self.target, "short_circuited").inc()
                raise ApiError(503, "DEPENDENCY_UNAVAILABLE", f"{self.target} indisponible (circuit ouvert)",
                               headers={"Retry-After": str(int(self.reset_timeout))})

    def on_success(self) -> None:
        self.failures = 0
        self._set(State.CLOSED)

    def on_failure(self) -> None:
        self.failures += 1
        if self.state is State.HALF_OPEN or self.failures >= self.threshold:
            self.opened_at = time.monotonic()
            self._set(State.OPEN)

    def _set(self, s: State) -> None:
        self.state = s
        BREAKER_STATE.labels(self.target).set(s.value)


class ResilientClient:
    """Un client par service appelé (ex. Catalogue, Stock, Paiement) : les pannes ne se propagent pas."""

    def __init__(self, target: str, base_url: str, *, connect_timeout: float, read_timeout: float,
                 max_retries: int, failure_threshold: int, reset_timeout_s: float, max_concurrency: int,
                 token_provider=None):
        self.target = target
        self.http = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(read_timeout, connect=connect_timeout))
        self.breaker = CircuitBreaker(target, failure_threshold, reset_timeout_s)
        self.bulkhead = asyncio.Semaphore(max_concurrency)
        self.max_retries = max_retries
        self.token_provider = token_provider

    async def request(self, method: str, url: str, *, idempotent: bool, **kw) -> httpx.Response:
        self.breaker.before_call()
        if self.token_provider:
            kw.setdefault("headers", {})["Authorization"] = f"Bearer {await self.token_provider()}"
        attempts = self.max_retries + 1 if idempotent else 1   # jamais de retry sur un appel non idempotent
        for attempt in range(attempts):
            try:
                async with self.bulkhead:
                    resp = await self.http.request(method, url, **kw)
                if resp.status_code >= 500:
                    raise httpx.HTTPStatusError("5xx", request=resp.request, response=resp)
                self.breaker.on_success()
                CALLS.labels(self.target, "ok").inc()
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError):
                self.breaker.on_failure()
                CALLS.labels(self.target, "error").inc()
                if attempt == attempts - 1 or self.breaker.state is State.OPEN:
                    raise ApiError(503, "DEPENDENCY_UNAVAILABLE", f"{self.target} ne répond pas",
                                   headers={"Retry-After": str(int(self.breaker.reset_timeout))}) from None
                await asyncio.sleep(min(2 ** attempt * 0.1, 2.0) * (0.5 + random.random()))  # backoff + gigue
        raise AssertionError("inatteignable")
