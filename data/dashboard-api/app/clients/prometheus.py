"""Client de l'API HTTP de Prometheus (profil obs) : une requête PromQL instantanée."""
import httpx

from ..core.config import settings


async def query(c: httpx.AsyncClient, promql: str) -> list[dict]:
    r = await c.get(f"{settings.prometheus_url}/api/v1/query", params={"query": promql})
    return r.json()["data"]["result"]
