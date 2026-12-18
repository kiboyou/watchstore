"""Job « pic d'échecs de paiement », démontré par make demo-refus.

Entrée : watchstore.payments.v1 (payment_captured, payment_refused), retard toléré 2 min.
Traitement : fenêtre glissante de 5 min avançant d'une minute sur tout le flux ; compte [refus, total]. Mode append :
une fenêtre est évaluée une fois, à sa clôture (watermark).
Sortie : alerte « payment_failure_spike » (critical, sujet « payments », déclencheur = début de fenêtre) si
refus >= ALERT_PAYMENT_MIN_FAILURES (5) et taux >= ALERT_PAYMENT_MIN_RATIO (0.3).
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import THRESHOLDS, Query, alert, epoch_ms

PAYMENTS = "watchstore.payments.v1"


def windows(events: DataFrame) -> DataFrame:
    return (events.withWatermark("event_time", "2 minutes")
            .groupBy(F.window("event_time", "5 minutes", "1 minute"))
            .agg(F.sum(F.when(F.col("event_type") == "payment_refused", 1).otherwise(0)).cast("long").alias("failures"),
                 F.count(F.lit(1)).alias("total"))
            .select(epoch_ms(F.col("window.start")).alias("start_ms"), epoch_ms(F.col("window.end")).alias("end_ms"), "failures", "total"))


def detect(rows: list) -> list:
    out = []
    for w in sorted(rows, key=lambda r: r["start_ms"]):
        ratio = w["failures"] / w["total"] if w["total"] else 0
        if w["failures"] >= THRESHOLDS.payment_min_failures and ratio >= THRESHOLDS.payment_min_ratio:
            out.append(alert("payment_failure_spike", "critical", "payments", str(w["start_ms"]),
                             f"{w['failures']} paiements refusés sur {w['total']} en 5 min", w["end_ms"]))
    return out


def handle(ctx, df: DataFrame, batch_id: int) -> None:
    ctx.emit_alerts(detect([r.asDict() for r in df.collect()]))


QUERIES = [Query("payment_failure_spike", PAYMENTS, windows, handle, mode="append", trigger="10 seconds")]
