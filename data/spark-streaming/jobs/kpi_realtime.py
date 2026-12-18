"""Job « KPI temps réel » : chiffres de la Vue d'ensemble dans analytics.kpi_windows.

Requête kpi_payments (watchstore.payments.v1) : fenêtre fixe d'une minute en temps métier, retard toléré 10 min
(watermark) ; orders_count = payment_captured, revenue_cents = somme des amount_cents capturés, payment_failures =
payment_refused. Mode update + déclencheur toutes les 10 s : à chaque micro-lot, le TOTAL de chaque minute touchée est
réécrit par upsert sur (window_start, metric). Le chiffre d'affaires d'une minute est donc visible au plus tard ~10 s
après un paiement, puis corrigé par les paiements tardifs jusqu'à la clôture (watermark) ; rien n'est compté deux fois.
Requête kpi_stockout (watchstore.inventory.v1, relu depuis le début) : dernier disponible connu par couple
produit|entrepôt (un événement plus ancien que l'état retenu est ignoré) ; stockout_rate = couples à 0 / couples connus,
écrit pour chaque minute où le stock a bougé (état après les mouvements de la minute).
batch_id de kpi_windows = numéro du micro-lot Spark qui a écrit la ligne.
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import MINUTE_MS, Query, arrival, epoch_ms, has, num, ordered_rows, round_half_up, text

PAYMENTS = "watchstore.payments.v1"
INVENTORY = "watchstore.inventory.v1"


def minute_totals(events: DataFrame) -> DataFrame:
    captured = F.col("event_type") == "payment_captured"
    return (events.withWatermark("event_time", "10 minutes")
            .groupBy(F.window("event_time", "1 minute"))
            .agg(F.sum(F.when(captured, 1).otherwise(0)).cast("long").alias("orders_count"),
                 F.sum(F.when(captured, num("amount_cents")).otherwise(0)).cast("long").alias("revenue_cents"),
                 F.sum(F.when(F.col("event_type") == "payment_refused", 1).otherwise(0)).cast("long").alias("payment_failures"))
            .select(epoch_ms(F.col("window.start")).alias("start_ms"), epoch_ms(F.col("window.end")).alias("end_ms"),
                    "orders_count", "revenue_cents", "payment_failures"))


def kpi_rows(totals: list) -> list:
    """(window_start_ms, window_end_ms, metric, value) : trois lignes par minute."""
    out = []
    for t in sorted(totals, key=lambda r: r["start_ms"]):
        for metric in ("orders_count", "revenue_cents", "payment_failures"):
            out.append((t["start_ms"], t["end_ms"], metric, t[metric]))
    return out


def handle_payments(ctx, df: DataFrame, batch_id: int) -> None:
    ctx.pg.upsert_kpis(kpi_rows([r.asDict() for r in df.collect()]), batch_id)


def stock_events(events: DataFrame) -> DataFrame:
    return (events.where(has("available") & has("product_id") & has("warehouse_id"))
            .select("event_time", *arrival(events), epoch_ms(F.col("event_time")).alias("time_ms"),
                    F.concat_ws("|", text("product_id"), text("warehouse_id")).alias("couple"), num("available").alias("available")))


def stockout_step(state: dict, rows: list) -> tuple:
    """state : {couple: [heure métier ms, disponible]} ; rows triées par heure métier. Renvoie (état, lignes KPI)."""
    couples = state.setdefault("couples", {})
    out, current = [], None

    def publish(minute_start):
        if couples:
            zero = sum(1 for _, a in couples.values() if a <= 0)
            out.append((minute_start, minute_start + MINUTE_MS, "stockout_rate", round_half_up(zero / len(couples), 4)))

    for r in rows:
        minute = r["time_ms"] // MINUTE_MS * MINUTE_MS
        if current is not None and minute != current:
            publish(current)
        previous = couples.get(r["couple"])
        if previous is not None and previous[0] > r["time_ms"]:
            continue                       # état déjà plus récent pour ce couple (désordre, rejeu)
        couples[r["couple"]] = [r["time_ms"], r["available"]]
        current = minute
    if current is not None:
        publish(current)
    return state, out


def handle_stockout(ctx, df: DataFrame, batch_id: int) -> None:
    store = ctx.state("kpi_stockout")
    state, rows = stockout_step(store.load(batch_id), ordered_rows(df, "time_ms", "couple", "available"))
    ctx.pg.upsert_kpis(rows, batch_id)
    store.save(batch_id, state)


QUERIES = [
    Query("kpi_payments", PAYMENTS, minute_totals, handle_payments, mode="update", trigger="10 seconds"),
    Query("kpi_stockout", INVENTORY, stock_events, handle_stockout, mode="append", trigger="10 seconds"),
]
