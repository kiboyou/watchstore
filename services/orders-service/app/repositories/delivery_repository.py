"""Accès aux tables couriers et deliveries du schéma orders (data/databases/postgres/sql/13_deliveries.sql).

Les lectures joignent la commande (adresse ship_*, nombre d'articles) et le client (nom, téléphone, pays). Le code du
client n'est lu que par code_of() et by_id_for_update() : jamais renvoyé par les listes (logistique, livreur).
"""
from uuid import UUID

DELIVERY_COLS = """d.delivery_id, d.order_id, d.order_ref, d.courier_id, k.name AS courier_name, d.status, d.attempts,
  d.assigned_at, d.closed_at, d.recipient_name, d.note, c.first_name || ' ' || c.last_name AS customer_name,
  c.phone AS customer_phone, o.ship_address, o.ship_postal_code, o.ship_city, c.country_code,
  (SELECT sum(quantity)::int FROM order_lines l WHERE l.order_id = d.order_id) AS items"""
JOINS = """FROM deliveries d JOIN couriers k USING (courier_id) JOIN orders o ON o.order_id = d.order_id
  JOIN customers c ON c.customer_id = o.customer_id"""


async def list_couriers(pool, active: bool | None) -> list[dict]:
    rows = await pool.fetch(
        "SELECT k.courier_id, k.name, k.phone, k.zone, k.active, "
        "count(*) FILTER (WHERE d.status = 'assigned')::int AS open_deliveries, "
        "count(*) FILTER (WHERE d.status = 'delivered' AND d.closed_at >= date_trunc('day', now()))::int AS delivered_today "
        "FROM couriers k LEFT JOIN deliveries d USING (courier_id) WHERE ($1::boolean IS NULL OR k.active = $1) "
        "GROUP BY k.courier_id ORDER BY k.active DESC, k.name", active)
    return [dict(r) for r in rows]


async def get_courier(conn, courier_id: UUID):
    return await conn.fetchrow("SELECT courier_id, name, phone, zone, active FROM couriers WHERE courier_id = $1", courier_id)


async def create_courier(pool, courier_id: UUID, name: str, phone: str | None, zone: str | None):
    return await pool.fetchrow("INSERT INTO couriers (courier_id, name, phone, zone) VALUES ($1, $2, $3, $4) "
                               "ON CONFLICT DO NOTHING RETURNING courier_id, name, phone, zone, active",
                               courier_id, name, phone, zone)


async def set_courier_active(pool, courier_id: UUID, active: bool):
    return await pool.fetchrow("UPDATE couriers SET active = $2 WHERE courier_id = $1 "
                               "RETURNING courier_id, name, phone, zone, active", courier_id, active)


async def list_deliveries(pool, status: str | None, limit: int) -> list[dict]:
    rows = await pool.fetch(f"SELECT {DELIVERY_COLS} {JOINS} WHERE ($1::text IS NULL OR d.status = $1) "
                            "ORDER BY d.assigned_at DESC LIMIT $2", status, limit)
    return [dict(r) for r in rows]


async def courier_deliveries(pool, courier_id: UUID) -> list[dict]:
    rows = await pool.fetch(f"SELECT {DELIVERY_COLS} {JOINS} WHERE d.courier_id = $1 AND (d.status = 'assigned' "
                            "OR d.closed_at >= now() - interval '24 hours') "
                            "ORDER BY d.status <> 'assigned', d.assigned_at", courier_id)
    return [dict(r) for r in rows]


async def get_delivery(conn, delivery_id: UUID) -> dict | None:
    r = await conn.fetchrow(f"SELECT {DELIVERY_COLS} {JOINS} WHERE d.delivery_id = $1", delivery_id)
    return dict(r) if r else None


async def last_for_order(conn, order_id: UUID, with_code: bool) -> dict | None:
    r = await conn.fetchrow(f"SELECT {DELIVERY_COLS}, d.code {JOINS} WHERE d.order_id = $1 "
                            "ORDER BY d.assigned_at DESC LIMIT 1", order_id)
    if r is None:
        return None
    d = dict(r)
    if not with_code or d["status"] != "assigned":
        d["code"] = None
    return d


async def lock_for_update(conn, delivery_id: UUID):
    return await conn.fetchrow("SELECT delivery_id, order_id, courier_id, status, code, attempts FROM deliveries "
                               "WHERE delivery_id = $1 FOR UPDATE", delivery_id)


async def insert(conn, order_id: UUID, order_ref: str, courier_id: UUID, code: str, by: str) -> UUID:
    return await conn.fetchval("INSERT INTO deliveries (order_id, order_ref, courier_id, code, assigned_by) "
                               "VALUES ($1, $2, $3, $4, $5) RETURNING delivery_id", order_id, order_ref, courier_id, code, by)


async def close(conn, delivery_id: UUID, status: str, recipient: str | None = None, note: str | None = None) -> None:
    await conn.execute("UPDATE deliveries SET status = $2, closed_at = now(), recipient_name = COALESCE($3, recipient_name), "
                       "note = COALESCE($4, note) WHERE delivery_id = $1", delivery_id, status, recipient, note)


async def wrong_code(conn, delivery_id: UUID) -> int:
    return await conn.fetchval("UPDATE deliveries SET attempts = attempts + 1 WHERE delivery_id = $1 RETURNING attempts",
                               delivery_id)
