"""Mesure de deux délais de bout en bout (cibles du sujet, tableau « temps réel par rôle ») :

1. logistics : un mouvement de stock (réception de 1 unité, POST /v1/inventory/{id}/receipts) jusqu'au nouveau taux de
   remplissage lu par l'onglet Logistique (GET /v1/logistics/warehouses/fill-rate). Chaîne : PostgreSQL > outbox >
   Debezium > Kafka > Spark Structured Streaming (warehouse_fill) > analytics.warehouse_fill > API Dashboard.
   Cible : p95 < 5 s à l'écran ; la console relit ce taux chaque seconde (ui/console/src/pages/Logistics.tsx),
   ce que simule un second observateur.
2. catalog_manager : un changement de prix (mutation GraphQL updateProduct) jusqu'au prix affiché par la boutique
   (GET http://shop:8000/api/products/{id}, ce que lit le navigateur via le storefront). Cible : < 1 min.

Lancé par : make latency-check (conteneur traffic-generator, profils stream et demo). Option : --runs (10 par défaut).
Comptes : logistics@ et catalog_manager@watchstore.local (DEMO_PASSWORD). Interrogation toutes les 0,2 s.
Écritures : N réceptions d'une unité (stock en plus, comme une vraie livraison fournisseur) ; le prix modifié est
remis à sa valeur d'origine après chaque essai. Sortie : rapport Markdown sur la sortie standard.
"""
import argparse
import asyncio
import os
import random
import time

import httpx

GATEWAY = os.environ.get("GATEWAY_URL", "http://traefik:8080")
SHOP = os.environ.get("SHOP_URL", "http://shop:8000")
WAREHOUSE, PRODUCT = "WH-LYO", "WS-000006"   # entrepôt secondaire, montre stockée à Lyon (07_seed_reference.sql)


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))] if s else 0.0


async def login(c: httpx.AsyncClient, role: str) -> dict:
    r = await c.post(f"{GATEWAY}/v1/auth/login", json={"email": f"{role}@watchstore.local", "password": os.environ["DEMO_PASSWORD"]})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def wait_for(check, timeout: float = 90, every: float = 0.2, phase: float = 0.0) -> float | None:
    """Délai jusqu'à ce que check() soit vrai, en l'interrogeant toutes les `every` s (après un décalage `phase`)."""
    t0 = time.monotonic()
    await asyncio.sleep(phase)
    while time.monotonic() - t0 < timeout:
        if await check():
            return time.monotonic() - t0
        await asyncio.sleep(every)
    return None


async def logistics(c: httpx.AsyncClient, runs: int) -> tuple[list[float], list[float]]:
    h = await login(c, "logistics")

    async def units() -> int:
        r = await c.get(f"{GATEWAY}/v1/logistics/warehouses/fill-rate", headers=h)
        return next(w["units"] for w in r.json() if w["warehouse_id"] == WAREHOUSE)

    delays, screens = [], []
    for _ in range(runs):
        before = await units()
        r = await c.post(f"{GATEWAY}/v1/inventory/{PRODUCT}/receipts", headers=h, json={"warehouse_id": WAREHOUSE, "quantity": 1})
        r.raise_for_status()

        async def seen(before: int = before) -> bool:
            return await units() > before

        # API interrogée toutes les 0,2 s (délai du pipeline), et écran : la console relit chaque seconde, à un instant
        # quelconque par rapport à l'événement (décalage aléatoire)
        api, screen = await asyncio.gather(wait_for(seen), wait_for(seen, every=1.0, phase=random.uniform(0, 1.0)))
        delays.append(api if api is not None else float("inf"))
        screens.append(screen if screen is not None else float("inf"))
        await asyncio.sleep(1)
    return delays, screens


async def catalog(c: httpx.AsyncClient, runs: int) -> list[float]:
    h = await login(c, "catalog_manager")
    q = "query($id: ID!) { product(productId: $id) { version price { cents } } }"
    m = ("mutation($id: ID!, $in: UpdateProductInput!) { updateProduct(productId: $id, input: $in) "
         "{ product { version price { cents } } } }")

    async def current() -> tuple[int, int]:
        r = await c.post(f"{GATEWAY}/v1/catalog/graphql", headers=h, json={"query": q, "variables": {"id": PRODUCT}})
        p = r.json()["data"]["product"]
        return p["version"], p["price"]["cents"]

    async def update(cents: int, version: int) -> None:
        r = await c.post(f"{GATEWAY}/v1/catalog/graphql", headers=h,
                         json={"query": m, "variables": {"id": PRODUCT, "in": {"priceCents": cents, "expectedVersion": version}}})
        r.raise_for_status()
        if r.json().get("errors"):
            raise RuntimeError(r.json()["errors"])

    delays = []
    for _ in range(runs):
        version, original = await current()
        target = original + 100   # +1 € le temps de l'essai
        await update(target, version)

        async def shown(target: int = target) -> bool:
            r = await c.get(f"{SHOP}/api/products/{PRODUCT}")
            body = r.json()
            body = body.get("product", body)
            return body["price"]["cents"] == target

        d = await wait_for(shown)
        delays.append(d if d is not None else float("inf"))
        version, _ = await current()
        await update(original, version)   # prix d'origine remis
        await asyncio.sleep(1)
    return delays


def line(label: str, target: str, d: list[float]) -> str:
    ok = [x for x in d if x != float("inf")]
    return (f"| {label} | {len(d)} | {pct(ok, 50):.1f} | {pct(ok, 95):.1f} | {max(ok):.1f} | {len(d) - len(ok)} | {target} |"
            if ok else f"| {label} | {len(d)} | — | — | — | {len(d)} | {target} |")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10)
    a = ap.parse_args()
    async with httpx.AsyncClient(timeout=10) as c:
        log, screen = await logistics(c, a.runs)
        cat = await catalog(c, a.runs)
    print(f"# Délais de bout en bout ({time.strftime('%Y-%m-%d %H:%M')}, {a.runs} essais chacun)\n")
    print("| Mesure | Essais | Médiane (s) | p95 (s) | Max (s) | Hors délai (90 s) | Cible |\n|---|---|---|---|---|---|---|")
    print(line(f"Réception de stock jusqu'à l'API Logistique ({WAREHOUSE})", "pipeline", log))
    print(line("Réception de stock jusqu'à l'onglet Logistique (relu chaque seconde)", "p95 < 5 s", screen))
    print(line(f"Changement de prix jusqu'à la boutique ({PRODUCT})", "< 60 s", cat))


if __name__ == "__main__":
    asyncio.run(main())
