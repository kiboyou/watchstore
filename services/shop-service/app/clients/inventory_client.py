"""Disponibilité d'une montre : GET /v1/inventory/{product_id} du service Inventory (Stock).

Entrées : ResilientClient « inventory » (app.state.inventory), identifiant produit.
Sortie : somme des quantités disponibles de tous les entrepôts (valeurs négatives ramenées à 0) ; 0 si Inventory ne répond pas 200.
"""


async def available(inventory, product_id: str) -> int:
    r = await inventory.request("GET", f"/v1/inventory/{product_id}", idempotent=True)
    return sum(max(0, row.get("available", 0)) for row in r.json()) if r.status_code == 200 else 0
