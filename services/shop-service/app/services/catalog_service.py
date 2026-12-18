"""Catalogue de la boutique : configuration du paiement, liste et fiche des montres ACTIVES seulement.

Entrées : app.state (clients catalog et inventory), filtres (catégorie, recherche de 80 caractères au plus, tri).
Sorties : {stripe_publishable_key, payment_provider} ; {items, total} ; fiche produit avec « available » (stock total).
Règle : un produit absent ou non ACTIVE > 404 NOT_FOUND ; un tri inconnu retombe sur NEWEST.
"""
from watchstore_common.errors import ApiError

from ..clients.catalog_client import LIST_QUERY, ONE_QUERY, gql
from ..clients.inventory_client import available
from ..core.config import settings

SORTS = {"nouveautes": "NEWEST", "prix-croissant": "PRICE_ASC", "prix-decroissant": "PRICE_DESC", "nom": "NAME_ASC"}


def shop_config() -> dict:
    return {"stripe_publishable_key": settings.stripe_publishable_key or None,
            "payment_provider": "stripe" if settings.stripe_publishable_key else "simulation"}


async def list_products(state, category: str | None, search: str | None, sort: str) -> dict:
    flt: dict = {"status": "ACTIVE"}
    if category:
        flt["category"] = category.upper()
    if search and search.strip():
        flt["search"] = search.strip()[:80]
    data = await gql(state.catalog, LIST_QUERY, {"filter": flt, "sort": SORTS.get(sort, "NEWEST")})
    return {"items": [e["node"] for e in data["products"]["edges"]], "total": data["products"]["totalCount"]}


async def get_product(state, product_id: str) -> dict:
    data = await gql(state.catalog, ONE_QUERY, {"ids": [product_id]})
    p = next((x for x in data["productsByIds"] if x and x.get("status") == "ACTIVE"), None)
    if p is None:
        raise ApiError(404, "NOT_FOUND", "Cette montre n'est plus disponible")
    p["available"] = await available(state.inventory, product_id)
    return p
