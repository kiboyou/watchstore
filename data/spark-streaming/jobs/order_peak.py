"""Job « pic de commandes ».

1. Fenêtre fixe d'une minute en temps métier (retard toléré 2 min, mode append) : commandes payées (payment_captured).
2. Détecteur à état (série unique) : somme des ALERT_ORDER_PEAK_WINDOW_MIN (5) dernières minutes comparée à la moyenne,
   ramenée à la même durée, des ALERT_ORDER_PEAK_BASELINE_MIN (30) minutes qui précèdent. Alerte « order_peak » (warning,
   sujet « orders », déclencheur = début de la minute) si recent >= ALERT_ORDER_PEAK_FACTOR (3) × attendu et
   recent >= ALERT_ORDER_PEAK_MIN_ORDERS (20). Une seule alerte par pic, réarmement au retour à la normale ; minutes sans
   commande = 0 ; aucune alerte tant que l'historique ne couvre pas la période de référence (préchauffage).
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .common import MINUTE_MS, THRESHOLDS, Query, alert, epoch_ms

PAYMENTS = "watchstore.payments.v1"


def minutes(events: DataFrame) -> DataFrame:
    return (events.where(F.col("event_type") == "payment_captured")
            .withWatermark("event_time", "2 minutes")
            .groupBy(F.window("event_time", "1 minute")).count()
            .select(epoch_ms(F.col("window.start")).alias("minute_ms"), F.col("count").alias("orders")))


class PeakDetector:
    def __init__(self, window_min: int, baseline_min: int, factor: float, min_orders: int):
        self.window_min, self.baseline_min, self.factor, self.min_orders = window_min, baseline_min, factor, min_orders

    @classmethod
    def from_env(cls) -> PeakDetector:
        t = THRESHOLDS
        return cls(t.order_peak_window_min, t.order_peak_baseline_min, t.order_peak_factor, t.order_peak_min_orders)

    def step(self, state: dict, counts: list) -> tuple:
        """state : {"per_minute": {ms: n}, "first": ms, "in_peak": bool} ; counts : [(minute_ms, commandes)] croissants."""
        per_minute = {int(k): v for k, v in state.get("per_minute", {}).items()}
        first, in_peak = state.get("first"), state.get("in_peak", False)
        out = []
        for current, orders in counts:
            if first is None:
                first = current
            per_minute[current] = orders
            short_start = current - (self.window_min - 1) * MINUTE_MS     # fenêtre courte : [short_start, current]
            base_start = short_start - self.baseline_min * MINUTE_MS      # référence : [base_start, short_start[
            recent = base = 0
            for minute in list(per_minute):
                if minute < base_start:
                    del per_minute[minute]                                # état borné
                elif minute >= short_start:
                    recent += per_minute[minute]
                else:
                    base += per_minute[minute]
            if first > base_start:
                continue                                                  # préchauffage : historique insuffisant
            expected = base * self.window_min / self.baseline_min
            peak = recent >= self.min_orders and recent >= self.factor * expected
            if peak and not in_peak:
                out.append(alert("order_peak", "warning", "orders", str(current),
                                 f"Pic de commandes : {recent} commandes payées en {self.window_min} min, contre {expected:.1f} "
                                 f"en moyenne sur les {self.baseline_min} min précédentes", current + MINUTE_MS))
                in_peak = True
            elif not peak:
                in_peak = False
        return {"per_minute": {str(k): v for k, v in per_minute.items()}, "first": first, "in_peak": in_peak}, out


def handle(ctx, df: DataFrame, batch_id: int) -> None:
    store = ctx.state("order_peak")
    counts = sorted((r["minute_ms"], r["orders"]) for r in df.collect())
    state, alerts = PeakDetector.from_env().step(store.load(batch_id), counts)
    ctx.emit_alerts(alerts)
    store.save(batch_id, state)


QUERIES = [Query("order_peak", PAYMENTS, minutes, handle, mode="append", trigger="10 seconds")]
