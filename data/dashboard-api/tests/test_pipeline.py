"""Écran Flux (services/platform_service.pipeline) : sources HTTP simulées par httpx.MockTransport, sans réseau.

Vérifie : les requêtes du driver Spark Structured Streaming (GET /status) sont renvoyées dans « streaming », triées par
nom ; une source injoignable (ici Prometheus et Kafka Connect) est listée dans « unavailable » sans faire échouer la réponse ;
le planning Ofelia est traduit en français.
Lancement : cd data/dashboard-api && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import os

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)
import httpx  # noqa: E402
from app.services import platform_service  # noqa: E402

STATUS = [{"name": "low_stock_alert", "topic": "watchstore.inventory.v1", "state": "RUNNING", "started": 1, "batches": 12,
           "last_batch": 2, "input_rows_per_second": 0.5, "processed_rows_per_second": 3.0, "batch_duration_ms": 800},
          {"name": "kpi_payments", "topic": "watchstore.payments.v1", "state": "RUNNING", "started": 1, "batches": 30,
           "last_batch": 2, "input_rows_per_second": 1.0, "processed_rows_per_second": 4.0, "batch_duration_ms": 900}]


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "spark-streaming" and request.url.path == "/status":
        return httpx.Response(200, json=STATUS)
    raise httpx.ConnectError("injoignable", request=request)


async def test_requetes_spark_et_sources_injoignables():
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        out = await platform_service.pipeline(c)
    assert [q["name"] for q in out["streaming"]] == ["kpi_payments", "low_stock_alert"]
    assert out["streaming"][0]["batches"] == 30 and out["streaming"][0]["topic"] == "watchstore.payments.v1"
    assert out["unavailable"] == ["prometheus (profil obs)", "kafka connect (profil stream)"]


async def test_spark_injoignable():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as c:
        out = await platform_service.pipeline(c)
    assert out["streaming"] == [] and "spark streaming (profil stream)" in out["unavailable"]


def test_planning_ofelia_lisible():
    assert platform_service.schedule("0 15 1 * * *") == "tous les jours à 01:15"
    assert platform_service.schedule("@every 1m") == "@every 1m"
