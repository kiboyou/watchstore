"""Job « taux de remplissage des entrepôts », onglet Logistique.

Entrée : watchstore.inventory.v1, événements portant on_hand et capacity_units. État par warehouse_id : dernier
on_hand de chaque produit et capacité. Pour chaque minute où le stock d'un entrepôt a bougé : units = somme des on_hand,
fill_pct = units / capacité (2 décimales), écrit dans analytics.warehouse_fill par upsert sur (warehouse_id, window_start),
statut saturation_proche au-dessus de ALERT_WAREHOUSE_PCT (90). Alerte « warehouse_saturation » (warning, sujet =
warehouse_id, déclencheur = fin de minute) au passage au-dessus du seuil ; réarmement en dessous.
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import MINUTE_MS, THRESHOLDS, Query, alert, arrival, epoch_ms, has, num, ordered_rows, round_half_up, text

INVENTORY = "watchstore.inventory.v1"


def stock_events(events: DataFrame) -> DataFrame:
    return (events.where(has("on_hand") & has("capacity_units") & has("warehouse_id"))
            .select("event_time", *arrival(events), epoch_ms(F.col("event_time")).alias("time_ms"),
                    text("warehouse_id").alias("warehouse_id"), text("product_id").alias("product_id"),
                    num("on_hand").alias("on_hand"), num("capacity_units").alias("capacity")))


def step(state: dict, rows: list) -> tuple:
    """state : {warehouse: {"units": {produit: on_hand}, "capacity": n, "saturated": bool}} ; rows triées par heure métier.
    Renvoie (état, mesures, alertes)."""
    threshold = THRESHOLDS.warehouse_pct
    fills, alerts = [], []
    by_wh: dict = {}
    for r in rows:
        by_wh.setdefault(r["warehouse_id"], []).append(r)

    for wh in sorted(by_wh):
        s = state.setdefault(wh, {"units": {}, "capacity": 0, "saturated": False})

        def publish(minute_start, s=s, wh=wh):
            cap = s["capacity"]
            if cap <= 0:
                return
            units = sum(s["units"].values())
            pct = round_half_up(100.0 * units / cap, 2)
            saturated = pct >= threshold
            fills.append({"warehouse_id": wh, "window_start_ms": minute_start, "units": units, "capacity": cap, "fill_pct": pct,
                          "status": "saturation_proche" if saturated else "normal"})
            end = minute_start + MINUTE_MS
            if saturated and not s["saturated"]:
                alerts.append(alert("warehouse_saturation", "warning", wh, str(end), f"Entrepôt {wh} rempli à {pct:.1f} %", end))
            s["saturated"] = saturated

        current = None
        for r in by_wh[wh]:
            minute = r["time_ms"] // MINUTE_MS * MINUTE_MS
            if current is not None and minute != current:
                publish(current)
            s["units"][r["product_id"]] = r["on_hand"]
            s["capacity"] = r["capacity"]
            current = minute
        if current is not None:
            publish(current)
    return state, fills, alerts


def handle(ctx, df: DataFrame, batch_id: int) -> None:
    store = ctx.state("warehouse_fill")
    state, fills, alerts = step(store.load(batch_id), ordered_rows(df, "time_ms", "warehouse_id", "product_id", "on_hand", "capacity"))
    ctx.pg.upsert_fills(fills)
    ctx.emit_alerts(alerts)
    store.save(batch_id, state)


# 1 s : cible logistics « événement vers écran p95 < 5 s » (make latency-check) ; topic inventory peu volumineux,
# un micro-lot vide coûte quelques millisecondes, un micro-lot avec données environ 1,7 s
QUERIES = [Query("warehouse_fill", INVENTORY, stock_events, handle, mode="append", trigger="1 second")]
