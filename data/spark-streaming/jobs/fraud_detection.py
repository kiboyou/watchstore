"""Job « détection de fraude par client » sur watchstore.payments.v1 (clé customer_id).

Requête fraud_velocity : fenêtre GLISSANTE de ALERT_FRAUD_WINDOW_MIN (10) min, pas d'1 min, par customer_id, retard
toléré 2 min, mode append (évaluée à la clôture) ; règles critiques : fraud_repeated_refusals (refus >=
ALERT_FRAUD_MAX_REFUSALS, 3), fraud_multiple_cards (empreintes distinctes >= ALERT_FRAUD_MAX_CARDS, 3), fraud_order_burst
(tentatives >= ALERT_FRAUD_MAX_ATTEMPTS, 6). Déclencheur = heure du premier paiement de la fenêtre : les fenêtres
glissantes qui contiennent la même rafale donnent le même identifiant, donc une seule alerte en base.
Requête fraud_amount : état par client (nombre et somme des paiements acceptés) ; fraud_abnormal_amount (warning) si
montant >= ALERT_FRAUD_AMOUNT_CEILING_CENTS (400000) ou, après 3 paiements acceptés, > ALERT_FRAUD_AMOUNT_FACTOR (5) ×
panier moyen. Sujet = customer_id ; lu par le Dashboard GET /v1/fraud/customers/{id} (blocage à la caisse).
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import THRESHOLDS, Query, alert, arrival, epoch_ms, num, ordered_rows, text

PAYMENTS = "watchstore.payments.v1"


def with_customer(events: DataFrame) -> DataFrame:
    return events.withColumn("customer_id", text("customer_id")).where(F.col("customer_id").isNotNull())


def velocity_windows(events: DataFrame) -> DataFrame:
    w = f"{THRESHOLDS.fraud_window_min} minutes"
    return (with_customer(events).withWatermark("event_time", "2 minutes")
            .groupBy("customer_id", F.window("event_time", w, "1 minute"))
            .agg(F.count(F.lit(1)).alias("attempts"),
                 F.sum(F.when(F.col("event_type") == "payment_refused", 1).otherwise(0)).cast("long").alias("refused"),
                 F.size(F.collect_set(text("card_fingerprint"))).alias("cards"),
                 F.min(epoch_ms(F.col("event_time"))).alias("first_ms"))
            .select("customer_id", epoch_ms(F.col("window.end")).alias("end_ms"), "attempts", "refused", "cards", "first_ms"))


def velocity_rules(rows: list) -> list:
    t = THRESHOLDS
    minutes = t.fraud_window_min
    out = []
    for s in sorted(rows, key=lambda r: (r["end_ms"], r["customer_id"])):
        c, trigger, at = s["customer_id"], str(s["first_ms"]), s["end_ms"]
        if s["refused"] >= t.fraud_max_refusals:
            out.append(alert("fraud_repeated_refusals", "critical", c, trigger, f"{s['refused']} paiements refusés en {minutes} min pour le même client", at))
        if s["cards"] >= t.fraud_max_cards:
            out.append(alert("fraud_multiple_cards", "critical", c, trigger, f"{s['cards']} cartes différentes essayées en {minutes} min (test de cartes ?)", at))
        if s["attempts"] >= t.fraud_max_attempts:
            out.append(alert("fraud_order_burst", "critical", c, trigger, f"{s['attempts']} tentatives de commande en {minutes} min (robot ?)", at))
    return out


def handle_velocity(ctx, df: DataFrame, batch_id: int) -> None:
    ctx.emit_alerts(velocity_rules([r.asDict() for r in df.collect()]))


def amount_events(events: DataFrame) -> DataFrame:
    return (with_customer(events)
            .select("event_time", *arrival(events), "event_id", "event_type", "customer_id",
                    epoch_ms(F.col("event_time")).alias("time_ms"), num("amount_cents").alias("amount")))


def amount_step(state: dict, rows: list) -> tuple:
    """state : {client: [paiements acceptés, somme des montants]} ; rows triées par heure métier. Renvoie (état, alertes)."""
    t = THRESHOLDS
    ceiling, factor = t.fraud_amount_ceiling_cents, t.fraud_amount_factor
    out = []
    for e in rows:
        n, total = state.get(e["customer_id"], [0, 0])
        avg = total / n if n else 0
        amount = e["amount"]
        if amount >= ceiling:
            out.append(alert("fraud_abnormal_amount", "warning", e["customer_id"], e["event_id"],
                             f"Commande de {amount / 100.0:.2f} € au-dessus du plafond de contrôle ({ceiling / 100.0:.2f} €)", e["time_ms"]))
        elif n >= 3 and amount > factor * avg:
            out.append(alert("fraud_abnormal_amount", "warning", e["customer_id"], e["event_id"],
                             f"Commande de {amount / 100.0:.2f} €, {amount / avg:.0f} fois le panier moyen du client ({avg / 100.0:.2f} €)", e["time_ms"]))
        if e["event_type"] == "payment_captured":
            state[e["customer_id"]] = [n + 1, total + amount]
    return state, out


def handle_amount(ctx, df: DataFrame, batch_id: int) -> None:
    store = ctx.state("fraud_amount")
    state, alerts = amount_step(store.load(batch_id), ordered_rows(df, "event_id", "event_type", "customer_id", "time_ms", "amount"))
    ctx.emit_alerts(alerts)
    store.save(batch_id, state)


QUERIES = [
    Query("fraud_velocity", PAYMENTS, velocity_windows, handle_velocity, mode="append", trigger="5 seconds"),
    Query("fraud_amount", PAYMENTS, amount_events, handle_amount, mode="append", trigger="5 seconds"),
]
