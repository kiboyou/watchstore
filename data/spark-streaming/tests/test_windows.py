"""Pic d'échecs de paiement, panier abandonné et remplissage des entrepôts."""
from conftest import MINUTE, event, raw_df
from jobs import abandoned_cart, payment_failure_spike, warehouse_fill
from jobs.common import valid


def rows(spark, build, messages):
    return [r.asDict() for r in build(valid(raw_df(spark, messages))).collect()]


def test_pic_d_echecs_de_paiement(spark):
    msgs = [event("payment_refused", i * 10_000) for i in range(5)] + [event("payment_captured", i * 10_000) for i in range(5)]
    out = payment_failure_spike.detect(rows(spark, payment_failure_spike.windows, msgs))
    assert out and {a["alert_type"] for a in out} == {"payment_failure_spike"} and {a["subject_id"] for a in out} == {"payments"}
    assert out[0]["message"] == "5 paiements refusés sur 10 en 5 min"
    assert payment_failure_spike.detect(rows(spark, payment_failure_spike.windows, msgs[:4] + msgs[5:])) == []   # 4 refus : sous le seuil


def test_panier_abandonne(spark):
    msgs = [event("add_to_cart", 0, session_id="S1", price_cents=8_000, quantity=2),
            event("remove_from_cart", MINUTE, session_id="S1", price_cents=5_000, quantity=1),
            event("add_to_cart", 0, session_id="S2", price_cents=50_000, quantity=1),
            event("checkout_started", MINUTE, session_id="S2"),
            event("add_to_cart", 0, session_id="S3", price_cents=5_000, quantity=1)]
    out = abandoned_cart.detect(rows(spark, abandoned_cart.sessions, msgs))
    assert [(a["subject_id"], a["message"]) for a in out] == [("S1", "Panier abandonné de 110.00 €")]
    assert out[0]["event_time_ms"] == MINUTE + 30 * MINUTE        # fin de session = dernier événement + 30 min


def test_remplissage_par_minute_et_alerte_de_saturation():
    def r(t, product, on_hand):
        return {"time_ms": t, "warehouse_id": "WH-1", "product_id": product, "on_hand": on_hand, "capacity": 100}
    st, fills, alerts = warehouse_fill.step({}, [r(1_000, "P1", 50), r(2_000, "P2", 30), r(61_000, "P1", 65)])
    assert [(f["window_start_ms"], f["units"], f["fill_pct"], f["status"]) for f in fills] == [
        (0, 80, 80.0, "normal"), (MINUTE, 95, 95.0, "saturation_proche")]
    assert [(a["alert_type"], a["subject_id"], a["event_time_ms"]) for a in alerts] == [("warehouse_saturation", "WH-1", 2 * MINUTE)]
    st, fills, alerts = warehouse_fill.step(st, [r(121_000, "P2", 31)])   # toujours saturé : pas de nouvelle alerte
    assert alerts == [] and fills[0]["fill_pct"] == 96.0
