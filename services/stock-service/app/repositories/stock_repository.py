"""Accès au schéma inventory : stock_levels, vue stock_available, warehouses, reservations, reservation_lines,
stock_movements et outbox (data/databases/postgres/sql/02_inventory.sql).

Entrées : une connexion ou le pool asyncpg (fournis par services/), identifiants de produit, d'entrepôt, de réservation.
Sorties : lignes asyncpg ; événements outbox stock_reserved, stock_released, stock_shipped, stock_changed (clé warehouse_id)
  publiés par Debezium dans watchstore.inventory.v1.
Règles : la fonction SQL reserve_line() refuse (asyncpg.RaiseError) si on_hand - reserved < quantité ;
  IDEM_CONSTRAINT = contrainte UNIQUE (idem_key) d'une réservation.
"""
from watchstore_common.events import write_outbox

IDEM_CONSTRAINT = "reservations_idem_key_key"   # UNIQUE (idem_key), data/databases/postgres/sql/02_inventory.sql


async def outbox(conn, warehouse_id: str, event_type: str, product_id: str, extra: dict):
    """Chaque événement de stock porte l'état complet de la ligne et la capacité de l'entrepôt :
  Spark Streaming n'a jamais besoin d'interroger la base (alerte de rupture, taux de remplissage)."""
    snap = await conn.fetchrow(
        "SELECT s.on_hand, s.reserved, s.on_hand - s.reserved AS available, s.reorder_threshold, w.capacity_units "
        "FROM stock_levels s JOIN warehouses w USING (warehouse_id) WHERE s.product_id = $1 AND s.warehouse_id = $2",
        product_id, warehouse_id)
    await write_outbox(conn, warehouse_id, event_type, "inventory-service",
                       {"product_id": product_id, "warehouse_id": warehouse_id, **dict(snap), **extra})


# ---- réservations ---------------------------------------------------------------------------------------------

async def find_reservation_by_key(conn, idem_key: str):
    return await conn.fetchrow("SELECT reservation_id, status FROM reservations WHERE idem_key = $1", idem_key)


async def insert_reservation(conn, order_id, idem_key: str):
    return await conn.fetchval("INSERT INTO reservations (order_id, idem_key) VALUES ($1, $2) RETURNING reservation_id", order_id, idem_key)


async def best_warehouse(conn, product_id: str, quantity: int):
    """Entrepôt qui a le plus de disponible pour cette quantité, ou None."""
    return await conn.fetchval(
        "SELECT warehouse_id FROM stock_available WHERE product_id = $1 AND available >= $2 "
        "ORDER BY available DESC LIMIT 1", product_id, quantity)


async def reserve_line(conn, reservation_id, product_id: str, warehouse_id: str, quantity: int) -> None:
    await conn.execute("SELECT reserve_line($1, $2, $3)", product_id, warehouse_id, quantity)
    await conn.execute("INSERT INTO reservation_lines VALUES ($1, $2, $3, $4)", reservation_id, product_id, warehouse_id, quantity)


async def lock_reservation_status(conn, reservation_id):
    return await conn.fetchval("SELECT status FROM reservations WHERE reservation_id = $1 FOR UPDATE", reservation_id)


async def reservation_lines(conn, reservation_id):
    return await conn.fetch("SELECT product_id, warehouse_id, quantity FROM reservation_lines WHERE reservation_id = $1", reservation_id)


async def give_back_line(conn, ln) -> None:
    """Libération (released, expired) : la quantité réservée redevient disponible."""
    await conn.execute("UPDATE stock_levels SET reserved = reserved - $3, updated_at = now() WHERE product_id=$1 AND warehouse_id=$2", *ln.values())


async def ship_line(conn, ln) -> None:
    """Confirmation : la montre sort du stock."""
    await conn.execute("UPDATE stock_levels SET reserved = reserved - $3, on_hand = on_hand - $3, updated_at = now() "
                       "WHERE product_id=$1 AND warehouse_id=$2", *ln.values())


async def insert_movement(conn, product_id: str, warehouse_id: str, delta: int, reason: str, ref_id: str | None) -> None:
    await conn.execute("INSERT INTO stock_movements (product_id, warehouse_id, delta, reason, ref_id) VALUES ($1,$2,$3,$4,$5)",
                       product_id, warehouse_id, delta, reason, ref_id)


async def set_reservation_status(conn, reservation_id, status: str) -> None:
    await conn.execute("UPDATE reservations SET status = $2 WHERE reservation_id = $1", reservation_id, status)


async def expiring_reservations(pool, limit: int):
    return await pool.fetch(
        "SELECT reservation_id, order_id FROM reservations WHERE status = 'active' AND expires_at < now() "
        "ORDER BY expires_at LIMIT $1", limit)   # index idx_resa_expiring


# ---- niveaux de stock et entrepôts --------------------------------------------------------------------------------

async def warehouses_with_fill(pool):
    return await pool.fetch(
        "SELECT w.*, COALESCE(SUM(s.on_hand),0)::int AS units_on_hand, "
        "ROUND(100.0 * COALESCE(SUM(s.on_hand),0) / w.capacity_units, 2) AS fill_pct "
        "FROM warehouses w LEFT JOIN stock_levels s USING (warehouse_id) GROUP BY w.warehouse_id")


async def low_stock(pool):
    return await pool.fetch("SELECT * FROM stock_available WHERE available <= reorder_threshold ORDER BY available")


async def product_stock(pool, product_id: str):
    return await pool.fetch("SELECT * FROM stock_available WHERE product_id = $1", product_id)


async def upsert_stock_level(conn, product_id: str, warehouse_id: str, on_hand: int, reorder_threshold: int | None) -> None:
    await conn.execute(
        "INSERT INTO stock_levels (product_id, warehouse_id, on_hand, reorder_threshold) VALUES ($1,$2,$3,COALESCE($4,2)) "
        "ON CONFLICT (product_id, warehouse_id) DO UPDATE SET on_hand = EXCLUDED.on_hand, "
        "reorder_threshold = COALESCE($4, stock_levels.reorder_threshold), updated_at = now(), version = stock_levels.version + 1",
        product_id, warehouse_id, on_hand, reorder_threshold)


async def receive_stock(conn, product_id: str, warehouse_id: str, quantity: int) -> dict:
    """Ajoute atomiquement une réception, même si plusieurs opérateurs la font en même temps."""
    row = await conn.fetchrow(
        "INSERT INTO stock_levels (product_id, warehouse_id, on_hand, version) VALUES ($1, $2, $3, 1) "
        "ON CONFLICT (product_id, warehouse_id) DO UPDATE SET on_hand = stock_levels.on_hand + EXCLUDED.on_hand, "
        "updated_at = now(), version = stock_levels.version + 1 "
        "RETURNING on_hand, reserved, reorder_threshold, version",
        product_id, warehouse_id, quantity)
    await insert_movement(conn, product_id, warehouse_id, quantity, "reception", None)
    return dict(row)
