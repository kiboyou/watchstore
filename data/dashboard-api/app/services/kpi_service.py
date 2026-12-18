"""KPI de la Vue d'ensemble : totaux depuis minuit comparés à hier à heure égale, courbe horaire.

Panier moyen = CA / commandes, calculé ici (les jobs n'écrivent jamais avg_basket_cents).
"""
from ..repositories import analytics_repository as repo


async def totals(pool, start_sql: str, end_sql: str) -> tuple[dict, object]:
    rows = await repo.kpi_totals(pool, start_sql, end_sql)
    m = {r["metric"]: int(r["v"]) for r in rows}
    orders, revenue = m.get("orders_count", 0), m.get("revenue_cents", 0)
    return ({"orders_count": orders, "revenue_cents": revenue, "avg_basket_cents": revenue // orders if orders else 0,
             "payment_failures": m.get("payment_failures", 0)},
            max((r["last"] for r in rows), default=None))


async def summary(pool) -> dict:
    today, last = await totals(pool, "date_trunc('day', now())", "now()")
    # Comparaison à période égale : hier, de minuit à la même heure qu'aujourd'hui
    previous, _ = await totals(pool, "date_trunc('day', now()) - interval '1 day'", "now() - interval '1 day'")
    stockout = await repo.last_stockout_rate(pool)
    freshness = await repo.seconds_since(pool, last) if last else None
    return {**today, "stockout_rate": float(stockout or 0), "data_freshness_seconds": freshness, "previous": previous}


async def hourly(pool, day_offset: int) -> list[dict]:
    return [dict(r) for r in await repo.hourly(pool, max(0, min(day_offset, 30)))]
