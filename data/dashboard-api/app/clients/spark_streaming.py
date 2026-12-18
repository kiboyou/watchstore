"""Client du driver Spark Structured Streaming (profil stream) : GET /status, une entrée par requête de streaming.

Servi par data/spark-streaming/jobs/monitoring.py : name, topic, state (RUNNING ou STOPPED), started (ms), batches
(micro-lots terminés), last_batch (ms), input_rows_per_second, processed_rows_per_second, batch_duration_ms.
Les mêmes valeurs sont exposées à Prometheus sur /metrics (séries watchstore_streaming_*).
"""
import httpx

from ..core.config import settings


async def queries(c: httpx.AsyncClient) -> list[dict]:
    r = await c.get(f"{settings.spark_streaming_url}/status")
    r.raise_for_status()
    return r.json()
