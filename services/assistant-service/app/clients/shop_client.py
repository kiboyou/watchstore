"""Lecture de l'API publique de la boutique (service shop), exactement comme le navigateur.

L'assistant ne détient aucun droit de plus que le client : le catalogue est public, le stock vient de la fiche produit,
et l'historique de commandes n'est lu qu'avec le cookie de session du client (ws_session) relayé tel quel ; le suivi
sans compte exige l'e-mail ET la référence (limite de débit de shop, adresse du client relayée dans X-Real-IP).
Entrées : SHOP_URL. Sorties : dicts JSON de shop ; None quand la ressource est absente ou refusée (401, 404, 429).
"""
import httpx


class Shop:
    def __init__(self, base_url: str):
        self.http = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(3.0, read=10.0))

    async def close(self) -> None:
        await self.http.aclose()

    async def products(self) -> list[dict]:
        r = await self.http.get("/api/products")
        r.raise_for_status()
        return r.json()["items"]

    async def product(self, product_id: str) -> dict | None:
        r = await self.http.get(f"/api/products/{product_id}")
        return r.json() if r.status_code == 200 else None

    async def my_orders(self, session: str, ip: str) -> list[dict] | None:
        r = await self.http.get("/api/account/orders", cookies={"ws_session": session}, headers={"X-Real-IP": ip})
        return r.json()["items"] if r.status_code == 200 else None

    async def me(self, session: str) -> dict | None:
        r = await self.http.get("/api/account/me", cookies={"ws_session": session})
        return r.json() if r.status_code == 200 else None

    async def lookup(self, email: str, ref: str, ip: str) -> dict | None:
        r = await self.http.get("/api/orders/lookup", params={"email": email, "ref": ref}, headers={"X-Real-IP": ip})
        return r.json() if r.status_code == 200 else None
