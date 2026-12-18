"""Santé des cibles Prometheus et instantané de toute la chaîne (écran Flux) : API > outbox > Debezium > Kafka >
Spark Structured Streaming / lake.

health : 503 DEPENDENCY_UNAVAILABLE si Prometheus est injoignable. pipeline : chaque source est interrogée en
parallèle ; une source muette est listée dans « unavailable » au lieu de faire échouer la réponse.
"""
import asyncio
import configparser

import httpx
from watchstore_common.errors import ApiError

from ..clients import kafka_connect, prometheus, spark_streaming
from ..core.config import settings


async def health() -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            up = await prometheus.query(c, "up")
            err = await prometheus.query(c, "service:error_ratio:5m")
            # Conteneur arrêté : sa cible disparaît de la découverte Docker, il n'a plus de série up.
            # Vu dans la dernière heure et absent maintenant : affiché « degraded » (contrat : ok ou degraded) au lieu de disparaître de l'écran.
            gone = await prometheus.query(c, 'group by (job, service, language) (max_over_time(up{job="watchstore"}[1h]))'
                                             ' unless on (service) up{job="watchstore"}')
    except httpx.HTTPError:   # profil obs arrêté : réponse explicite plutôt qu'une 500
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Prometheus indisponible (profil obs)") from None
    errors = {e["metric"].get("instance"): float(e["value"][1]) for e in err}
    # service et language viennent des labels Docker (relabel_configs de Prometheus)
    return sorted([{"target": r["metric"]["instance"], "job": r["metric"]["job"],
                    "service": r["metric"].get("service", r["metric"]["instance"]), "language": r["metric"].get("language"),
                    "status": "ok" if r["value"][1] == "1" and errors.get(r["metric"]["instance"], 0) <= 0.01 else "degraded"}
                   for r in up] + [{"target": r["metric"]["service"], "job": r["metric"].get("job"),
                                    "service": r["metric"]["service"], "language": r["metric"].get("language"),
                                    "status": "degraded"} for r in gone], key=lambda h: h["service"])


def schedule(spec: str) -> str:
    """« 0 15 1 * * * » (format Ofelia, avec secondes) > « tous les jours à 01:15 »."""
    p = spec.split()
    if len(p) == 6 and p[3:] == ["*", "*", "*"] and p[1].isdigit() and p[2].isdigit():
        return f"tous les jours à {int(p[2]):02d}:{int(p[1]):02d}"
    return spec


def lake_jobs() -> list[dict]:
    ini = configparser.ConfigParser(interpolation=None)   # les commandes contiennent « date +%F »
    ini.read(settings.ofelia_config)
    jobs = []
    for section in ini.sections():
        name = section.split('"')[1] if '"' in section else section
        script = ini[section].get("command", "").split("run-job.sh", 1)[-1].strip().strip('"').split()
        jobs.append({"job": name, "schedule": schedule(ini[section].get("schedule", "")), "script": script[0] if script else None})
    return jobs


async def pipeline(c: httpx.AsyncClient) -> dict:
    out: dict = {"services": [], "topics": [], "consumers": [], "connectors": [], "streaming": [], "lake": lake_jobs(), "unavailable": []}

    async def from_prometheus():
        q = prometheus.query
        up, rps, err, offsets, rates, lag, batch, rows = await asyncio.gather(
            q(c, "up"), q(c, "sum by (service) (rate(http_requests_total[1m]))"),
            q(c, 'sum by (service) (rate(http_requests_total{status=~"5.."}[5m])) / clamp_min(sum by (service) (rate(http_requests_total[5m])), 1e-9)'),
            q(c, "sum by (topic) (kafka_topic_partition_current_offset)"),
            q(c, "sum by (topic) (rate(kafka_topic_partition_current_offset[1m]))"),
            q(c, "sum by (consumergroup, topic) (kafka_consumergroup_lag)"),
            q(c, "watchstore_batch_last_success_timestamp_seconds"), q(c, "watchstore_batch_rows"))

        def val(rs: list[dict], key: str) -> dict:
            return {r["metric"].get(key): float(r["value"][1]) for r in rs}
        r_rps, r_err, r_rate = val(rps, "service"), val(err, "service"), val(rates, "topic")
        out["services"] = sorted(({"service": r["metric"].get("service", r["metric"]["instance"]), "language": r["metric"].get("language"),
                                   "up": r["value"][1] == "1", "rps": round(r_rps.get(r["metric"].get("service"), 0), 2),
                                   "error_ratio": round(r_err.get(r["metric"].get("service"), 0), 4)} for r in up), key=lambda s: s["service"])
        out["topics"] = sorted(({"topic": t, "messages": int(v), "per_second": round(r_rate.get(t, 0), 2)}
                                for t, v in val(offsets, "topic").items() if t and not t.startswith("_")), key=lambda t: t["topic"])
        out["consumers"] = sorted(({"group": r["metric"].get("consumergroup"), "topic": r["metric"].get("topic"), "lag": int(float(r["value"][1]))}
                                   for r in lag), key=lambda x: (x["group"] or "", x["topic"] or ""))
        done = {r["metric"].get("job_name"): float(r["value"][1]) for r in batch}
        counts: dict = {}
        for r in rows:
            counts.setdefault(r["metric"].get("job_name"), {})[r["metric"].get("kind")] = int(float(r["value"][1]))
        for j in out["lake"]:
            key = (j["script"] or "").removesuffix(".py")
            j["last_success"] = done.get(key) or done.get(j["job"])
            j["rows"] = counts.get(key) or counts.get(j["job"]) or {}

    async def from_connect():
        data = await kafka_connect.connectors(c)
        out["connectors"] = [{"name": n, "state": v["status"]["connector"]["state"], "tasks": [t["state"] for t in v["status"]["tasks"]],
                              "type": v["status"].get("type")} for n, v in sorted(data.items())]

    async def from_spark():
        keys = ("name", "topic", "state", "started", "batches", "last_batch", "input_rows_per_second", "processed_rows_per_second", "batch_duration_ms")
        out["streaming"] = sorted(({k: q.get(k) for k in keys} for q in await spark_streaming.queries(c)), key=lambda q: q["name"])

    results = await asyncio.gather(from_prometheus(), from_connect(), from_spark(), return_exceptions=True)
    for name, res in zip(("prometheus (profil obs)", "kafka connect (profil stream)", "spark streaming (profil stream)"), results, strict=True):
        if isinstance(res, Exception):
            out["unavailable"].append(name)
    return out
