"""Recherche sûre dans Loki : recherche filtrée, vue par trace, statistiques d'erreurs, liste des services.

Entrées : client Loki (app.state.loki), filtres validés par logql.py, période (start, end).
Sorties : dictionnaires JSON ; lignes masquées par security/masking.py, triées de la plus récente à la plus ancienne
(vue par trace : ordre chronologique).
Règles : période de MAX_RANGE_HOURS (24 h) au plus (422 INVALID_RANGE) ; MAX_LINES (500) lignes au plus ; filtre
invalide > 422 INVALID_FILTER ; Loki injoignable ou en erreur > 502 LOG_BACKEND_ERROR (clients/loki_client.py).
"""
import time
from datetime import UTC, datetime, timedelta

from watchstore_common.errors import ApiError

from ..clients import loki_client
from ..core.config import settings
from ..security.masking import mask
from . import logql


def _range(start: datetime | None, end: datetime | None) -> tuple[int, int]:
    end = end or datetime.now(UTC)
    start = start or end - timedelta(hours=1)
    if end - start > timedelta(hours=settings.max_range_hours) or start >= end:
        raise ApiError(422, "INVALID_RANGE", f"Période invalide ou supérieure à {settings.max_range_hours} h")
    return int(start.timestamp() * 1e9), int(end.timestamp() * 1e9)


async def _query(loki, q: str, start: int, end: int, limit: int) -> list[dict]:
    body = await loki_client.get(loki, "/loki/api/v1/query_range", {"query": q, "start": start, "end": end,
                                                                    "limit": min(limit, settings.max_lines), "direction": "backward"})
    out = []
    for stream in body["data"]["result"]:
        for ts, line in stream["values"]:
            out.append({"ts": datetime.fromtimestamp(int(ts) / 1e9, UTC).isoformat(), **stream["stream"], "line": mask(line)})
    return sorted(out, key=lambda e: e["ts"], reverse=True)


def _build(f: logql.LogFilter) -> str:
    try:
        return logql.build(f)
    except logql.InvalidFilter as e:
        raise ApiError(422, "INVALID_FILTER", str(e)) from None


async def search(loki, service: list[str] | None, level: list[str] | None, language: str | None, category: str | None,
                 trace_id: str | None, text: str | None, start: datetime | None, end: datetime | None, limit: int) -> dict:
    q = _build(logql.LogFilter(service, level, language, category, trace_id, text))
    s, e = _range(start, end)
    t0 = time.monotonic()
    lines = await _query(loki, q, s, e, limit)
    return {"query": q, "count": len(lines), "took_ms": int((time.monotonic() - t0) * 1000), "lines": lines}


async def by_trace(loki, trace_id: str) -> dict:
    q = _build(logql.LogFilter(trace_id=trace_id))
    end = datetime.now(UTC)                      # une seule lecture de l'horloge : sinon la période dépasse 24 h (422)
    s, e = _range(end - timedelta(hours=settings.max_range_hours), end)
    lines = sorted(await _query(loki, q, s, e, settings.max_lines), key=lambda x: x["ts"])
    return {"trace_id": trace_id, "services": sorted({x.get("service", "?") for x in lines}), "lines": lines,
            "jaeger_url": f"{settings.jaeger_url.rstrip('/')}/trace/{trace_id}"}


async def stats(loki, window_minutes: int) -> list[dict]:
    w = max(1, min(window_minutes, 1440))
    body = await loki_client.get(loki, "/loki/api/v1/query", {"query": f'sum by (service, level) (count_over_time({{project="watchstore"}}[{w}m]))'})
    rows = [{**x["metric"], "count": int(float(x["value"][1]))} for x in body["data"]["result"]]
    rank = {"critical": 0, "error": 1, "warning": 2}
    return sorted(rows, key=lambda x: (rank.get(x.get("level"), 9), -x["count"]))


async def services(loki) -> list:
    return (await loki_client.get(loki, "/loki/api/v1/label/service/values")).get("data", [])
