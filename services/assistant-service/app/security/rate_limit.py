"""Limite de débit en mémoire : CHAT_PER_IP_PER_5MIN questions par adresse (X-Real-IP posé par le Nginx de storefront).

Une génération mobilise le CPU plusieurs secondes : sans limite, un seul visiteur bloquerait l'assistant pour tous.
Fenêtre glissante (deque d'horodatages) ; les adresses inactives sont purgées au passage. Propre à chaque réplica.
"""
import time
from collections import deque

from fastapi import Request
from watchstore_common.errors import ApiError

from ..core.config import settings

WINDOW = 300.0
_hits: dict[str, deque] = {}


def client_ip(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def limit(request: Request) -> None:
    now, ip = time.monotonic(), client_ip(request)
    if len(_hits) > 10_000:
        for k in [k for k, d in _hits.items() if not d or now - d[-1] > WINDOW]:
            del _hits[k]
    d = _hits.setdefault(ip, deque())
    while d and now - d[0] > WINDOW:
        d.popleft()
    if len(d) >= settings.chat_per_ip_per_5min:
        raise ApiError(429, "RATE_LIMITED", "Beaucoup de questions d'un coup : patientez quelques minutes",
                       headers={"Retry-After": str(int(WINDOW - (now - d[0])) + 1)})
    d.append(now)
