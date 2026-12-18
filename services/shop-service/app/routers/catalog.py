"""Routes du catalogue : GET /api/config, GET /api/products, GET /api/products/{product_id}.

Entrées : paramètres de requête category, search, sort (nouveautes, prix-croissant, prix-decroissant, nom).
Sorties : JSON de services/catalog_service.py (502 CATALOG_ERROR si Catalog échoue, 404 si le produit n'est plus en vente).
"""
from fastapi import APIRouter, Request

from ..services import catalog_service

router = APIRouter()


@router.get("/api/config")
async def config():
    return catalog_service.shop_config()


@router.get("/api/products")
async def products(request: Request, category: str | None = None, search: str | None = None, sort: str = "nouveautes"):
    return await catalog_service.list_products(request.app.state, category, search, sort)


@router.get("/api/products/{product_id}")
async def product(product_id: str, request: Request):
    return await catalog_service.get_product(request.app.state, product_id)
