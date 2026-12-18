"""Appels au service Orders : clients (GET/POST /v1/customers) et commandes (POST /v1/orders, GET /v1/orders, GET /v1/orders/{id}).

Entrées : ResilientClient « orders » (app.state.orders), e-mail, identifiant client, corps des requêtes.
Sorties : find_customer() > customer_id ou None ; customer_orders() > itérateur de toutes les commandes du client (suit
next_cursor par pages de 100, MAX_ORDER_PAGES pages au plus, 502 ORDER_ERROR si Orders échoue) ; create_customer(),
create_order() et get_order() > réponse httpx brute, interprétée par services/checkout_service.py.
Règle : la commande part avec Idempotency-Key web-<checkout_id> ; même clé = même réponse, le retry ne débite jamais deux fois.
"""
from collections.abc import AsyncIterator

import httpx
from watchstore_common.errors import ApiError

MAX_ORDER_PAGES = 50                # garde-fou : 50 pages de 100, soit 5 000 commandes par client au plus


async def find_customer(orders, email: str) -> str | None:
    r = await orders.request("GET", "/v1/customers", idempotent=True, params={"email": email})
    return r.json()["customer_id"] if r.status_code == 200 else None


async def customer_orders(orders, cid: str) -> AsyncIterator[dict]:
    """Toutes les commandes d'un client, de la plus récente à la plus ancienne : suit next_cursor d'Orders
    (GET /v1/orders?customer_id=, pages de 100) au lieu de s'arrêter aux 100 dernières."""
    params: dict = {"customer_id": cid, "limit": 100}
    for _ in range(MAX_ORDER_PAGES):
        r = await orders.request("GET", "/v1/orders", idempotent=True, params=params)
        if r.status_code != 200:
            raise ApiError(502, "ORDER_ERROR", "Historique des commandes momentanément indisponible")
        page = r.json()
        for o in page["items"]:
            yield o
        if not page.get("next_cursor"):
            return
        params = {**params, "cursor": page["next_cursor"]}


async def create_customer(orders, payload: dict) -> httpx.Response:
    return await orders.request("POST", "/v1/customers", idempotent=False, json=payload)


async def create_order(orders, checkout_id, payload: dict) -> httpx.Response:
    return await orders.request(
        "POST", "/v1/orders", idempotent=True,            # même clé = même réponse : le retry ne débite jamais deux fois
        headers={"Idempotency-Key": f"web-{checkout_id}"}, json=payload)


async def get_order(orders, order_id: str) -> dict:
    return (await orders.request("GET", f"/v1/orders/{order_id}", idempotent=True)).json()
