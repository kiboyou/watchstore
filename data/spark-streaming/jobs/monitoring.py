"""État des requêtes pour Prometheus et pour l'écran Flux du Dashboard.

Serveur HTTP du driver (port STREAMING_METRICS_PORT, défaut 9108) :
- /metrics : format Prometheus, une série par requête (label query) ;
  watchstore_streaming_query_active (1 si la requête tourne), watchstore_streaming_batch_id (dernier micro-lot),
  watchstore_streaming_last_progress_timestamp_seconds, watchstore_streaming_input_rows_per_second,
  watchstore_streaming_processed_rows_per_second, watchstore_streaming_batch_duration_seconds (micro-lot complet,
  commit du checkpoint compris), watchstore_streaming_state_rows (lignes d'état Spark) ;
- /status : JSON [{name, topic, state, started, batches, last_batch, input_rows_per_second, processed_rows_per_second,
  batch_duration_ms}] lu par data/dashboard-api (GET /v1/platform/pipeline).
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

REGISTRY = CollectorRegistry()
_G = {name: Gauge(f"watchstore_streaming_{name}", doc, ["query"], registry=REGISTRY) for name, doc in (
    ("query_active", "1 si la requête Structured Streaming tourne"),
    ("batch_id", "Numéro du dernier micro-lot terminé"),
    ("last_progress_timestamp_seconds", "Heure du dernier micro-lot terminé"),
    ("input_rows_per_second", "Débit d'entrée du dernier micro-lot"),
    ("processed_rows_per_second", "Débit de traitement du dernier micro-lot"),
    ("batch_duration_seconds", "Durée du dernier micro-lot, commit du checkpoint compris"),
    ("state_rows", "Lignes dans l'état Spark de la requête"),
)}


def _ms(ts: str | None) -> int | None:
    if not ts:
        return None
    return int(datetime.strptime(ts.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp() * 1000)


class Monitor:
    def __init__(self, spark, topics: dict):
        self.spark, self.topics, self.started = spark, topics, {}
        self.snapshot: list = []

    def refresh(self) -> None:
        out = []
        for q in self.spark.streams.active:
            name = q.name
            self.started.setdefault(name, int(time.time() * 1000))
            p = q.lastProgress or {}
            d = p.get("durationMs") or {}
            item = {"name": name, "topic": self.topics.get(name), "state": "RUNNING" if q.isActive else "STOPPED",
                    "started": self.started[name], "batches": (p.get("batchId", -1) + 1) if p else 0,
                    "last_batch": _ms(p.get("timestamp")), "input_rows_per_second": round(p.get("inputRowsPerSecond") or 0, 2),
                    "processed_rows_per_second": round(p.get("processedRowsPerSecond") or 0, 2),
                    "batch_duration_ms": d.get("triggerExecution")}
            out.append(item)
            _G["query_active"].labels(name).set(1 if q.isActive else 0)
            if p:
                _G["batch_id"].labels(name).set(p.get("batchId", 0))
                _G["last_progress_timestamp_seconds"].labels(name).set((item["last_batch"] or 0) / 1000)
                _G["input_rows_per_second"].labels(name).set(item["input_rows_per_second"])
                _G["processed_rows_per_second"].labels(name).set(item["processed_rows_per_second"])
                _G["batch_duration_seconds"].labels(name).set((d.get("triggerExecution") or 0) / 1000)
                _G["state_rows"].labels(name).set(sum(s.get("numRowsTotal", 0) for s in p.get("stateOperators") or []))
        self.snapshot = sorted(out, key=lambda x: x["name"])

    def serve(self, port: int) -> None:
        monitor = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):   # noqa: N802 : nom imposé par http.server
                if self.path.startswith("/metrics"):
                    body, ctype = generate_latest(REGISTRY), CONTENT_TYPE_LATEST
                elif self.path.startswith("/status"):
                    body, ctype = json.dumps(monitor.snapshot).encode(), "application/json"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):   # pas de ligne de log par requête de Prometheus
                pass

        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True, name="metrics-http").start()

        def loop():
            while True:
                try:
                    self.refresh()
                except Exception:   # noqa: BLE001 : la supervision ne doit jamais arrêter le streaming
                    pass
                time.sleep(5)
        threading.Thread(target=loop, daemon=True, name="metrics-refresh").start()
