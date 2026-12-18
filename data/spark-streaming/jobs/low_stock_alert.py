"""Job « rupture de stock proche », cas d'usage principal de la démo (make demo-rupture).

Entrée : watchstore.inventory.v1 ; chaque événement porte l'état complet de la ligne (available, reorder_threshold,
product_id, warehouse_id). Règle par couple produit|entrepôt : une alerte « low_stock » au passage sous le seuil
(available <= reorder_threshold), critical si available = 0, sinon warning, sujet = product_id, déclencheur = event_id ;
réarmement quand le disponible repasse au-dessus du seuil. État « déjà alerté » oublié après 7 jours (état borné).
Sorties : analytics.alerts et watchstore.alerts.v1.
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import Query, alert, arrival, epoch_ms, has, num, ordered_rows, text

INVENTORY = "watchstore.inventory.v1"
TTL_MS = 7 * 24 * 3600 * 1000


def stock_events(events: DataFrame) -> DataFrame:
    return (events.where(has("available") & has("reorder_threshold"))
            .select("event_time", *arrival(events), "event_id", epoch_ms(F.col("event_time")).alias("time_ms"),
                    text("product_id").alias("product_id"), text("warehouse_id").alias("warehouse_id"),
                    num("available").alias("available"), num("reorder_threshold").alias("threshold")))


def step(state: dict, rows: list) -> tuple:
    """state : {"alerted": {couple: heure ms de l'alerte}} ; rows dans l'ordre d'arrivée. Renvoie (état, alertes)."""
    alerted = state.setdefault("alerted", {})
    out = []
    for r in rows:
        key = f"{r['product_id']}|{r['warehouse_id']}"
        already = key in alerted
        if r["available"] <= r["threshold"] and not already:
            severity = "critical" if r["available"] == 0 else "warning"
            out.append(alert("low_stock", severity, r["product_id"], r["event_id"],
                             f"{r['product_id']} : plus que {r['available']} en stock à {r['warehouse_id']} (seuil {r['threshold']})",
                             r["time_ms"]))
            alerted[key] = r["time_ms"]
        elif r["available"] > r["threshold"] and already:
            del alerted[key]               # réarmement après réassort
    if rows:
        horizon = max(r["time_ms"] for r in rows) - TTL_MS
        for key in [k for k, t in alerted.items() if t < horizon]:
            del alerted[key]
    return state, out


def handle(ctx, df: DataFrame, batch_id: int) -> None:
    store = ctx.state("low_stock_alert")
    state, alerts = step(store.load(batch_id), ordered_rows(df, "event_id", "time_ms", "product_id", "warehouse_id", "available", "threshold"))
    ctx.emit_alerts(alerts)
    store.save(batch_id, state)


QUERIES = [Query("low_stock_alert", INVENTORY, stock_events, handle, mode="append", trigger="10 seconds")]
