"""Job « panier abandonné ».

Entrée : watchstore.clickstream.v1 (add_to_cart, remove_from_cart, checkout_started du générateur de trafic), retard
toléré 5 min. Traitement : fenêtre de SESSION par session_id, 30 min d'inactivité (session_window de Spark) ; valeur
du panier = somme de price_cents × quantity (au moins 1), retraits déduits. Mode append : une session est évaluée
une fois close. Sortie : alerte « abandoned_cart » (info, sujet = session_id, déclencheur = début de session) si
aucun checkout_started et panier >= ALERT_CART_MIN_CENTS (10000, soit 100 €).
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import THRESHOLDS, Query, alert, epoch_ms, num, text

CLICKSTREAM = "watchstore.clickstream.v1"


def sessions(events: DataFrame) -> DataFrame:
    line = num("price_cents") * F.greatest(F.lit(1).cast("long"), num("quantity"))
    delta = (F.when(F.col("event_type") == "add_to_cart", line)
             .when(F.col("event_type") == "remove_from_cart", -line).otherwise(F.lit(0).cast("long")))
    return (events.withColumn("session_id", text("session_id")).where(F.col("session_id").isNotNull())
            .withWatermark("event_time", "5 minutes")
            .groupBy("session_id", F.session_window("event_time", "30 minutes"))
            .agg(F.sum(delta).cast("long").alias("cart_cents"),
                 F.max(F.when(F.col("event_type") == "checkout_started", 1).otherwise(0)).alias("checkout"))
            .select("session_id", epoch_ms(F.col("session_window.start")).alias("start_ms"),
                    epoch_ms(F.col("session_window.end")).alias("end_ms"), "cart_cents", "checkout"))


def detect(rows: list) -> list:
    return [alert("abandoned_cart", "info", s["session_id"], str(s["start_ms"]), f"Panier abandonné de {s['cart_cents'] / 100.0:.2f} €", s["end_ms"])
            for s in sorted(rows, key=lambda r: (r["start_ms"], r["session_id"]))
            if not s["checkout"] and s["cart_cents"] >= THRESHOLDS.cart_min_cents]


def handle(ctx, df: DataFrame, batch_id: int) -> None:
    ctx.emit_alerts(detect([r.asDict() for r in df.collect()]))


QUERIES = [Query("abandoned_cart", CLICKSTREAM, sessions, handle, mode="append", trigger="10 seconds")]
