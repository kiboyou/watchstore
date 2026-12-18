"""Endpoints /v1/warehouses et /v1/inventory du service Stock (équivalent d'un controller Spring). Aucune logique métier.

Entrées : requêtes via Traefik (admin, analyst, logistics, catalog_manager) ou de svc-catalog (GET/PUT /v1/inventory/{id},
  scope inventory:init pour l'écriture).
Sorties : entrepôts avec fill_pct et status ; niveaux StockLevel ; {product_id, updated} (services/stock_service.py).
"""
from fastapi import APIRouter, Request
from watchstore_common.security import require_role

from ..schemas.contract_models import StockReceiptRequest, Warehouse  # noqa: F401  (modèles générés depuis le contrat)
from ..services import stock_service

router = APIRouter()


@router.get("/v1/warehouses", dependencies=[require_role("admin", "analyst", "logistics")])
async def warehouses(request: Request):
    return await stock_service.warehouses(request.app.state.pool)


@router.get("/v1/inventory/low-stock", dependencies=[require_role("admin", "catalog_manager", "analyst", "logistics")])
async def low_stock(request: Request):
    return await stock_service.low_stock(request.app.state.pool)


@router.get("/v1/inventory/{product_id}", dependencies=[require_role("admin", "catalog_manager", "analyst", "logistics", "service_account")])
async def product_stock(request: Request, product_id: str):
    return await stock_service.product_stock(request.app.state.pool, product_id)


@router.put("/v1/inventory/{product_id}", dependencies=[require_role("admin", "logistics", "service_account", scope="inventory:init")])
async def set_stock(request: Request, product_id: str, body: dict):
    return await stock_service.set_stock(request.app.state.pool, product_id, body)


@router.post("/v1/inventory/{product_id}/receipts", status_code=201,
             dependencies=[require_role("admin", "logistics")])
async def receive_stock(request: Request, product_id: str, body: StockReceiptRequest):
    return await stock_service.receive_stock(
        request.app.state.pool, product_id, body.warehouse_id, body.quantity)
