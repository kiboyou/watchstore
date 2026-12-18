"""Logique métier des niveaux de stock et des entrepôts.

Entrées : pool asyncpg (app.state.pool), product_id, corps {levels[{warehouse_id, on_hand, reorder_threshold?}], reason}.
Sorties : listes StockLevel (vue stock_available) ; entrepôts avec units_on_hand, fill_pct et status ; {product_id, updated}.
Règles : status = saturation_proche quand fill_pct atteint alert_threshold_pct ; chaque niveau modifié écrit stock_changed
  dans l'outbox, dans la même transaction.
"""
from watchstore_common.errors import ApiError

from ..repositories import stock_repository as repo


async def warehouses(pool) -> list[dict]:
    rows = await repo.warehouses_with_fill(pool)
    return [{**dict(r), "status": "saturation_proche" if r["fill_pct"] >= r["alert_threshold_pct"] else "normal"} for r in rows]


async def low_stock(pool) -> list[dict]:
    return [dict(r) for r in await repo.low_stock(pool)]


async def product_stock(pool, product_id: str) -> list[dict]:
    return [dict(r) for r in await repo.product_stock(pool, product_id)]


async def set_stock(pool, product_id: str, body: dict) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        for lvl in body["levels"]:
            await repo.upsert_stock_level(conn, product_id, lvl["warehouse_id"], lvl["on_hand"], lvl.get("reorder_threshold"))
            await repo.outbox(conn, lvl["warehouse_id"], "stock_changed", product_id, {"reason": body["reason"]})
    return {"product_id": product_id, "updated": len(body["levels"])}


async def receive_stock(pool, product_id: str, warehouse_id: str, quantity: int) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        if not await conn.fetchval("SELECT 1 FROM warehouses WHERE warehouse_id = $1", warehouse_id):
            raise ApiError(404, "WAREHOUSE_NOT_FOUND", f"Entrepôt inconnu : {warehouse_id}")
        stock = await repo.receive_stock(conn, product_id, warehouse_id, quantity)
        await repo.outbox(conn, warehouse_id, "stock_changed", product_id,
                          {"reason": "reception", "quantity": quantity})
    return {
        "product_id": product_id,
        "warehouse_id": warehouse_id,
        "quantity_received": quantity,
        "on_hand": stock["on_hand"],
        "available": stock["on_hand"] - stock["reserved"],
        "version": stock["version"],
    }
