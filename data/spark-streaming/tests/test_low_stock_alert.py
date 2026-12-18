"""Rupture de stock proche : une alerte par passage sous le seuil, réarmement après réassort (équivalent de LowStockDetectorTest)."""
from conftest import FakeContext, Stream, event
from jobs import low_stock_alert


def row(available, i):
    return {"event_id": f"e{i}", "time_ms": i, "product_id": "WS-000001", "warehouse_id": "WH-REI", "available": available, "threshold": 2}


def test_alerte_unique_et_rearmement():
    _, out = low_stock_alert.step({}, [row(a, i) for i, a in enumerate([3, 2, 1, 5, 0])])
    assert len(out) == 2
    assert [a["severity"] for a in out] == ["warning", "critical"]
    assert out[0]["subject_id"] == "WS-000001" and out[0]["message"] == "WS-000001 : plus que 2 en stock à WH-REI (seuil 2)"


def test_etat_conserve_entre_micro_lots(spark, tmp_path):
    ctx = FakeContext(spark, tmp_path)
    s = Stream(spark, tmp_path, low_stock_alert.QUERIES[0], ctx)
    p = {"product_id": "WS-1", "warehouse_id": "W", "reorder_threshold": 2}
    s.add(event("stock_reserved", 1_000, available=2, **p))
    s.add(event("stock_reserved", 2_000, available=1, **p))          # déjà alerté (état relu du lot précédent)
    s.add(event("stock_received", 3_000, available=9, **p), event("stock_reserved", 4_000, available=0, **p))
    assert [a["severity"] for a in ctx.alerts] == ["warning", "critical"]
