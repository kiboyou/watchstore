"""KPI : total de la minute publié pendant la minute puis corrigé (équivalent de EarlyUpdatesTest) ; taux de rupture
(équivalent de StockoutTrackerTest)."""
from conftest import MINUTE, FakeContext, Stream, event
from jobs import kpi_realtime
from jobs.kpi_realtime import stockout_step


def by_metric(rows):
    return {(r[0], r[2]): r[3] for r in rows}


def test_total_de_la_minute_publie_en_continu_puis_cloture(spark, tmp_path):
    ctx = FakeContext(spark, tmp_path)
    s = Stream(spark, tmp_path, kpi_realtime.QUERIES[0], ctx)

    s.add(event("payment_captured", 1_000, amount_cents=1_000), event("payment_captured", 2_000, amount_cents=1_000))
    assert by_metric(ctx.kpis[-1]) == {(0, "orders_count"): 2, (0, "revenue_cents"): 2_000, (0, "payment_failures"): 0}

    # nouveau paiement dans la même minute : le TOTAL de la minute est republié (upsert), pas un delta
    s.add(event("payment_captured", 30_000, amount_cents=500), event("payment_refused", 40_000, amount_cents=900))
    assert by_metric(ctx.kpis[-1]) == {(0, "orders_count"): 3, (0, "revenue_cents"): 2_500, (0, "payment_failures"): 1}

    # paiement tardif de 9 min : encore dans le retard toléré (10 min), la minute 0 est corrigée
    s.add(event("payment_captured", 9 * MINUTE, amount_cents=100))
    s.add(event("payment_captured", 50_000, amount_cents=100))
    assert by_metric(ctx.kpis[-1])[(0, "orders_count")] == 4

    # un paiement 11 min plus tard fait passer le watermark au-delà de la minute 0 : elle est close
    s.add(event("payment_captured", 11 * MINUTE, amount_cents=100))
    s.add(event("payment_captured", 5_000, amount_cents=100))     # trop tard : ignoré
    assert all(r[0] != 0 for batch in ctx.kpis[-2:] for r in batch)
    assert all(r[1] - r[0] == MINUTE for batch in ctx.kpis for r in batch)


def ev(product, warehouse, available, t):
    return {"couple": f"{product}|{warehouse}", "available": available, "time_ms": t}


def test_taux_de_rupture_par_minute_et_desordre_ignore():
    state, out = stockout_step({}, [ev("P1", "WH-REI", 5, 1_000), ev("P2", "WH-REI", 0, 2_000)])
    assert out == [(0, MINUTE, "stockout_rate", 0.5)]
    rows = sorted([ev("P2", "WH-REI", 3, 61_000), ev("P1", "WH-REI", 0, 62_000), ev("P3", "WH-PAR", 0, 63_000)], key=lambda r: r["time_ms"])
    state, out = stockout_step(state, rows)
    assert out == [(MINUTE, 2 * MINUTE, "stockout_rate", 0.6667)]
    state, out = stockout_step(state, [ev("P1", "WH-REI", 7, 61_500)])   # plus ancien que l'état retenu : ignoré
    assert out == [] and state["couples"]["P1|WH-REI"] == [62_000, 0]
    assert stockout_step(state, [])[1] == []                             # aucun mouvement : aucune ligne


def test_taux_de_rupture_dans_le_flux(spark, tmp_path):
    ctx = FakeContext(spark, tmp_path)
    s = Stream(spark, tmp_path, kpi_realtime.QUERIES[1], ctx)
    s.add(event("stock_reserved", 1_000, product_id="P1", warehouse_id="W", available=5, reorder_threshold=2),
          event("stock_reserved", 2_000, product_id="P2", warehouse_id="W", available=0, reorder_threshold=2))
    s.add(event("stock_reserved", 61_000, product_id="P2", warehouse_id="W", available=4, reorder_threshold=2))
    assert ctx.kpis == [[(0, MINUTE, "stockout_rate", 0.5)], [(MINUTE, 2 * MINUTE, "stockout_rate", 0.0)]]
