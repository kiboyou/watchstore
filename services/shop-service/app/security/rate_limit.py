"""Limite de débit anti-rafale, en mémoire et propre à chaque réplica (complète les règles de fraude du temps réel).

Entrées : requête HTTP (IP lue dans X-Real-IP posé par Nginx du storefront, sinon l'IP de la connexion), e-mail, action
(register, login, checkout, lookup).
Mécanisme : fenêtre glissante de WINDOW_S (10 min) par clé « action:ip:<ip> » et « action:mail:<e-mail> », plafonds
CHECKOUT_PER_IP_PER_10MIN et CHECKOUT_PER_EMAIL_PER_10MIN ; les clés inactives depuis 10 min sont purgées au plus une
fois par minute (_purge), la mémoire ne garde que le trafic récent.
Sortie : limit() lève ApiError 429 TOO_MANY_ATTEMPTS (en-tête Retry-After: 120) et journalise rate_limited.
"""
import logging
import time
from collections import defaultdict, deque

from fastapi import Request
from watchstore_common.errors import ApiError
from watchstore_common.logs import log

from ..core.config import settings

logger = logging.getLogger("shop")

WINDOW_S = 600                      # fenêtre glissante de la limite de débit (10 min)
PURGE_EVERY_S = 60                  # balayage des clés inactives au plus une fois par minute
_hits: dict[str, deque] = defaultdict(deque)
_last_purge = 0.0


def _purge(now: float) -> None:
    """Oublie les clés (IP, e-mail) sans tentative depuis WINDOW_S : la mémoire ne garde que le trafic récent."""
    global _last_purge
    if now - _last_purge < PURGE_EVERY_S:
        return
    _last_purge = now
    for key in [k for k, q in _hits.items() if not q or now - q[-1] > WINDOW_S]:
        del _hits[key]


def limit(request: Request, email: str, action: str) -> None:
    """Anti-rafale en mémoire (par réplica) : complète les règles de fraude du temps réel, qui voient l'historique complet."""
    now = time.monotonic()
    _purge(now)
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    for key, cap in ((f"{action}:ip:{ip}", settings.checkout_per_ip_per_10min), (f"{action}:mail:{email.lower()}", settings.checkout_per_email_per_10min)):
        q = _hits[key]
        while q and now - q[0] > WINDOW_S:
            q.popleft()
        if len(q) >= cap:
            log(logger, logging.WARNING, "rate_limited", action=action)
            raise ApiError(429, "TOO_MANY_ATTEMPTS", "Trop de tentatives : réessayez dans quelques minutes", {"Retry-After": "120"})
        q.append(now)
