"""Requêtes SQL sur le schéma analytics (écrit par les jobs Spark Structured Streaming de data/spark-streaming).

Tables nommées sans préfixe : le search_path du rôle svc_analytics vaut analytics. Les fragments SQL de kpi_totals
sont écrits en dur par le service : ne jamais y insérer un paramètre utilisateur.
"""
KPI_METRICS = "('orders_count','revenue_cents','payment_failures')"


async def kpi_totals(pool, start_sql: str, end_sql: str) -> list:
    """Somme de chaque métrique entre deux expressions SQL fixes (sur now()) et heure du dernier calcul."""
    return await pool.fetch(
        "SELECT metric, SUM(value) AS v, MAX(computed_at) AS last FROM kpi_windows "
        f"WHERE window_start >= {start_sql} AND window_start < {end_sql} "
        f"AND metric IN {KPI_METRICS} GROUP BY metric")


async def last_stockout_rate(pool):
    return await pool.fetchval("SELECT value FROM kpi_windows WHERE metric = 'stockout_rate' ORDER BY window_start DESC LIMIT 1")


async def seconds_since(pool, ts) -> int:
    return await pool.fetchval("SELECT EXTRACT(EPOCH FROM now() - $1)::int", ts)


async def hourly(pool, day_offset: int) -> list:
    return await pool.fetch(
        "SELECT date_trunc('hour', window_start) AS hour, "
        "COALESCE(SUM(value) FILTER (WHERE metric = 'orders_count'), 0)::int AS orders, "
        "COALESCE(SUM(value) FILTER (WHERE metric = 'revenue_cents'), 0)::bigint AS revenue_cents, "
        "COALESCE(SUM(value) FILTER (WHERE metric = 'payment_failures'), 0)::int AS payment_failures "
        f"FROM kpi_windows WHERE metric IN {KPI_METRICS} "
        "AND window_start >= date_trunc('day', now()) - make_interval(days => $1) "
        "AND window_start < date_trunc('day', now()) - make_interval(days => $1) + interval '1 day' "
        "GROUP BY 1 ORDER BY 1", day_offset)


async def fraud_alerts(pool, customer_id: str, minutes: int) -> list:
    return await pool.fetch(
        "SELECT alert_type, severity, message, detected_at FROM alerts WHERE subject_id = $1 AND alert_type LIKE 'fraud\\_%' "
        "AND detected_at > now() - make_interval(mins => $2) ORDER BY detected_at DESC LIMIT 20",
        customer_id, minutes)


async def latest_alerts(pool, limit: int) -> list:
    return await pool.fetch("SELECT * FROM alerts ORDER BY detected_at DESC LIMIT $1", limit)


async def last_alert_time(pool):
    return await pool.fetchval("SELECT COALESCE(MAX(detected_at), now()) FROM alerts")


async def alerts_after(pool, ts) -> list:
    return await pool.fetch("SELECT * FROM alerts WHERE detected_at > $1 ORDER BY detected_at", ts)


async def warehouse_fill(pool) -> list:
    return await pool.fetch("SELECT DISTINCT ON (warehouse_id) * FROM warehouse_fill ORDER BY warehouse_id, window_start DESC")
