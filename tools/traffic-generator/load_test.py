"""Test de charge de WatchStore : performance de l'API, intégrité de la base sous charge, quotas, plans d'exécution.

Lancé par : make load-test (conteneur traffic-generator, profils stream et demo). Options : --duration (s par palier),
--levels (concurrences testées, ex. 5,10,20).
Quatre parties, toutes par les vraies API derrière Traefik (compte technique svc-web), comme un client réel :
1. Lectures : requête GraphQL du catalogue (MongoDB), N clients simultanés par palier ; latences p50/p95/p99, débit.
   Puis l'API Dashboard avec le compte analyst (DEMO_PASSWORD), et la fraîcheur des KPI pendant les écritures.
2. Écritures : POST /v1/orders, N clients simultanés ; carte de test 0000 : la Saga complète tourne (réservation, paiement
   refusé, compensation, outbox) et rend le stock, donc le test se rejoue sans vider le stock de la démo.
3. Intégrité sous charge (lecture seule, rôle backup_ro) : chaque commande acceptée existe une fois en base, avec ses
   lignes ; aucun stock négatif ni réservé > disponible ; stock identique avant et après (compensation complète) ;
   10 envois simultanés de la même Idempotency-Key = 1 commande.
4. Quotas : rafale de 1 000 requêtes sans jeton (4 processus) ; la limite de Traefik (50/s, pointe 100) doit répondre 429.
Puis EXPLAIN (ANALYZE, BUFFERS) des requêtes clés de l'onglet Commandes et de la console : index utilisé, durée.
Sortie : un rapport Markdown sur la sortie standard (résultats commentés dans tests/charge/README.md). Écritures : seulement
les commandes du test (Idempotency-Key load-<run>-..., statut payment_failed), visibles dans la console comme les autres.
Les 429 ne comptent pas comme des erreurs : ce sont les quotas qui jouent leur rôle ; ils sont rejoués après Retry-After.
"""
import argparse
import asyncio
import os
import random
import re
import time
import uuid
from concurrent.futures import ProcessPoolExecutor

import asyncpg
import httpx

GATEWAY = os.environ.get("GATEWAY_URL", "http://traefik:8080")
CATALOG = "query { products(filter: { status: ACTIVE }, first: 50) { edges { node { productId name category currentPrice { cents } } } } }"
RUN = uuid.uuid4().hex[:8]


def burst_proc(n: int) -> dict[int, int]:
    """Processus de la rafale de quotas : n GET /v1/orders simultanés sans jeton ; renvoie {code HTTP: nombre}."""
    async def go() -> dict[int, int]:
        out: dict[int, int] = {}
        async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=n)) as c:
            for r in await asyncio.gather(*(c.get(f"{GATEWAY}/v1/orders") for _ in range(n)), return_exceptions=True):
                k = r.status_code if isinstance(r, httpx.Response) else 0
                out[k] = out.get(k, 0) + 1
        return out
    return asyncio.run(go())


def body_code(r: httpx.Response) -> str:
    try:
        return f"{r.status_code} {r.json().get('code', '')}".strip()
    except ValueError:
        return str(r.status_code)


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


class Stats:
    def __init__(self) -> None:
        self.lat: list[float] = []   # ms, réponses non 429
        self.codes: dict[int, int] = {}
        self.retries_429 = 0
        self.errors = 0              # exceptions réseau ou 5xx

    def row(self, label: str, conc: int, seconds: float) -> str:
        n = len(self.lat)
        five = sum(v for k, v in self.codes.items() if k >= 500) + self.errors
        codes = ", ".join(f"{k}:{v}" for k, v in sorted(self.codes.items()))
        return (f"| {label} | {conc} | {n} | {n / seconds:.1f} | {pct(self.lat, 50):.0f} | {pct(self.lat, 95):.0f} | "
                f"{pct(self.lat, 99):.0f} | {100 * five / max(n, 1):.2f} % | {self.retries_429} | {codes} |")


async def call(client: httpx.AsyncClient, st: Stats, method: str, url: str, **kw) -> httpx.Response | None:
    for _ in range(20):
        t = time.perf_counter()
        try:
            r = await client.request(method, url, **kw)
        except httpx.HTTPError:
            st.errors += 1
            return None
        if r.status_code == 429:
            st.retries_429 += 1
            await asyncio.sleep(max(float(r.headers.get("Retry-After", 1) or 1), 0.2))
            continue
        st.lat.append((time.perf_counter() - t) * 1000)
        st.codes[r.status_code] = st.codes.get(r.status_code, 0) + 1
        return r
    return None


async def run_level(conc: int, seconds: float, job) -> Stats:
    st, stop = Stats(), time.monotonic() + seconds

    async def worker(i: int) -> None:
        k = 0
        while time.monotonic() < stop:
            await job(st, f"{conc}-{i}", k)
            k += 1

    await asyncio.gather(*(worker(i) for i in range(conc)))
    return st


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=20)
    ap.add_argument("--levels", default="5,10,20")
    a = ap.parse_args()
    levels = [int(x) for x in a.levels.split(",")]
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
    async with httpx.AsyncClient(timeout=30, limits=limits) as client:
        r = await client.post(f"{GATEWAY}/v1/auth/token", json={"client_id": "svc-web", "api_key": os.environ["SVC_WEB_API_KEY"]})
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        r = await client.post(f"{GATEWAY}/v1/catalog/graphql", headers=h, json={"query": CATALOG})
        products = [e["node"] for e in r.json()["data"]["products"]["edges"]]
        conn = await asyncpg.connect(os.environ["ANALYTICS_DSN"])
        # Montres en stock ; la carte de test 0000 fait refuser le paiement : la Saga entière tourne (réservation, paiement,
        # compensation, outbox) et le stock est rendu. Le test est rejouable et ne vide pas le stock de la démo.
        stocked = {r["product_id"] for r in await conn.fetch(
            "SELECT product_id FROM inventory.stock_levels GROUP BY 1 HAVING sum(on_hand - reserved) > 0")}
        cheap = [p for p in products if p["productId"] in stocked and p["category"] != "BRACELET"] or products[:15]
        snapshot = "SELECT product_id, warehouse_id, on_hand, reserved FROM inventory.stock_levels ORDER BY 1, 2"
        stock_before = [tuple(r) for r in await conn.fetch(snapshot)]
        buyers = [str(x["customer_id"]) for x in await conn.fetch("SELECT customer_id FROM orders.customers LIMIT 100")]

        print(f"# Résultats du test de charge (run {RUN})\n")
        print(f"Date : {time.strftime('%Y-%m-%d %H:%M')} · paliers de {a.duration:.0f} s · via Traefik (quota 50 req/s, pointe 100)\n")
        head = ("| Scénario | Clients simultanés | Réponses | Débit (req/s) | p50 (ms) | p95 (ms) | p99 (ms) | Erreurs 5xx | 429 rejoués | Codes |\n"
                "|---|---|---|---|---|---|---|---|---|---|")

        async def read_job(st: Stats, i: int, k: int) -> None:
            await call(client, st, "POST", f"{GATEWAY}/v1/catalog/graphql", headers=h, json={"query": CATALOG})

        accepted: list[str] = []
        refused: dict[str, int] = {}

        async def write_job(st: Stats, i: int, k: int) -> None:
            key = f"load-{RUN}-{i}-{k}"
            body = {"customer_id": random.choice(buyers), "lines": [{"product_id": random.choice(cheap)["productId"], "quantity": 1}],
                    "shipping": {"address": "1 rue du Test", "postal_code": "75011", "city": "Paris"},
                    "payment": {"method": "card", "card_last4": "0000"}}
            r = await call(client, st, "POST", f"{GATEWAY}/v1/orders", headers={**h, "Idempotency-Key": key}, json=body)
            if r is not None and r.status_code == 402:   # Saga menée au bout : paiement refusé, stock rendu
                accepted.append(key)
            elif r is not None:
                code = body_code(r)
                refused[code] = refused.get(code, 0) + 1

        print("## 1. Lectures (catalogue GraphQL, MongoDB)\n\n" + head)
        for c in levels:
            print((await run_level(c, a.duration, read_job)).row("GraphQL products", c, a.duration), flush=True)
        # 1 bis. API Dashboard avec le compte analyste (cible du rôle analyst : p95 < 500 ms)
        if os.environ.get("DEMO_PASSWORD"):
            r = await client.post(f"{GATEWAY}/v1/auth/login",
                                  json={"email": "analyst@watchstore.local", "password": os.environ["DEMO_PASSWORD"]})
            if r.status_code == 200:
                ha = {"Authorization": f"Bearer {r.json()['access_token']}"}

                async def dash_job(st: Stats, i: str, k: int) -> None:
                    path = ("/v1/dashboard/summary", "/v1/dashboard/orders-hourly", "/v1/dashboard/alerts")[k % 3]
                    await call(client, st, "GET", f"{GATEWAY}{path}", headers=ha)

                print("\n## 1 bis. API Dashboard (compte analyst : summary, orders-hourly, alerts)\n\n" + head)
                for c in levels:
                    print((await run_level(c, a.duration, dash_job)).row("API Dashboard", c, a.duration), flush=True)
            else:
                print(f"\n(API Dashboard non testée : connexion analyst refusée, {r.status_code})")
        print("\n## 2. Écritures (POST /v1/orders, Saga complète avec compensation)\n\n" + head)
        fresh: list[tuple[float, int]] = []   # (secondes depuis le début des écritures, âge du dernier calcul)
        sampling, w0 = True, time.monotonic()

        async def sample_freshness() -> None:   # cible analyst : KPI recalculés depuis moins de 60 s
            while sampling:
                v = await conn.fetchval("SELECT EXTRACT(EPOCH FROM now() - MAX(computed_at))::int FROM analytics.kpi_windows")
                if v is not None:
                    fresh.append((time.monotonic() - w0, v))
                await asyncio.sleep(1)

        sampler = asyncio.create_task(sample_freshness())
        for c in levels:
            print((await run_level(c, a.duration, write_job)).row("Création de commande", c, a.duration), flush=True)
        sampling = False
        await sampler
        # Sans trafic, les KPI ne sont pas recalculés : on sépare le premier recalcul (délai entre les premiers événements
        # et l'écran) de la fraîcheur en régime établi (âge du dernier calcul une fois le flux en cours).
        first = next((i for i, (t, v) in enumerate(fresh) if v <= t), None)
        if first is not None:
            steady = [v for _, v in fresh[first:]]
            print(f"\nKPI : premier recalcul {fresh[first][0]:.0f} s après les premières commandes ; fraîcheur ensuite "
                  f"({len(steady)} mesures, une par seconde) : médiane {pct(steady, 50):.0f} s, p95 {pct(steady, 95):.0f} s, "
                  f"max {max(steady)} s (cible analyst < 60 s)")

        # Idempotence sous concurrence : 10 envois simultanés de la même clé
        key = f"load-{RUN}-dup"
        body = {"customer_id": buyers[0], "lines": [{"product_id": cheap[0]["productId"], "quantity": 1}],
                "shipping": {"address": "1 rue du Test", "postal_code": "75011", "city": "Paris"}, "payment": {"method": "card", "card_last4": "0000"}}
        dup = Stats()
        await asyncio.gather(*(call(client, dup, "POST", f"{GATEWAY}/v1/orders", headers={**h, "Idempotency-Key": key}, json=body) for _ in range(10)))
        await asyncio.sleep(5)   # dernières compensations (libération du stock)

        # 3. Intégrité
        n_keys = await conn.fetchval("SELECT count(*) FROM orders.idempotency_keys k JOIN orders.orders o ON o.order_id = k.order_id "
                                     "WHERE k.idem_key LIKE $1 AND k.idem_key <> $2 AND o.status = 'payment_failed'", f"load-{RUN}-%", key)
        orphans = await conn.fetchval(
            "SELECT count(*) FROM orders.idempotency_keys k LEFT JOIN orders.orders o ON o.order_id = k.order_id "
            "WHERE k.idem_key LIKE $1 AND o.order_id IS NULL", f"load-{RUN}-%")
        no_lines = await conn.fetchval(
            "SELECT count(*) FROM orders.idempotency_keys k JOIN orders.orders o ON o.order_id = k.order_id "
            "WHERE k.idem_key LIKE $1 AND NOT EXISTS (SELECT 1 FROM orders.order_lines l WHERE l.order_id = o.order_id)", f"load-{RUN}-%")
        dup_orders = await conn.fetchval("SELECT count(DISTINCT order_id) FROM orders.idempotency_keys WHERE idem_key = $1", key)
        stock_after = [tuple(r) for r in await conn.fetch(snapshot)]
        moved = sum(1 for x, y in zip(stock_before, stock_after, strict=False) if x != y) + abs(len(stock_before) - len(stock_after))
        bad_stock = await conn.fetchval("SELECT count(*) FROM inventory.stock_levels WHERE on_hand < 0 OR reserved < 0 OR reserved > on_hand")
        statuses = await conn.fetch(
            "SELECT o.status::text AS s, count(*) AS n FROM orders.idempotency_keys k JOIN orders.orders o ON o.order_id = k.order_id "
            "WHERE k.idem_key LIKE $1 GROUP BY 1 ORDER BY 2 DESC", f"load-{RUN}-%")
        ok = len(accepted) == n_keys and orphans == 0 and no_lines == 0 and dup_orders == 1 and bad_stock == 0 and moved == 0
        print("\n## 3. Intégrité de la base après la charge\n")
        print("| Contrôle | Attendu | Mesuré |\n|---|---|---|")
        print(f"| Sagas terminées (402, paiement refusé) retrouvées en payment_failed | {len(accepted)} | {n_keys} |")
        print(f"| Clé d'idempotence sans commande (orpheline) | 0 | {orphans} |")
        print(f"| Refus métier pendant la charge (non comptés comme erreurs) | — | {refused or 'aucun'} |")
        print(f"| Commandes sans ligne | 0 | {no_lines} |")
        print(f"| 10 envois simultanés de la même Idempotency-Key | 1 commande | {dup_orders} (codes {dict(sorted(dup.codes.items()))}) |")
        print(f"| Stocks négatifs ou réservé > stock | 0 | {bad_stock} |")
        print(f"| Lignes de stock modifiées après compensation (tout rendu) | 0 | {moved} sur {len(stock_before)} |")
        final = ", ".join(f"{x['s']} {x['n']}" for x in statuses)
        print(f"| Statuts finaux des commandes du test | — | {final} |")
        print(f"\n**Intégrité : {'OK' if ok else 'ÉCHEC'}**\n")

        # 4. Quotas : 4 processus en parallèle pour dépasser le débit d'un seul client Python
        t0 = time.perf_counter()
        loop = asyncio.get_running_loop()
        with ProcessPoolExecutor(4) as pool:
            parts = await asyncio.gather(*(loop.run_in_executor(pool, burst_proc, 250) for _ in range(4)))
        codes: dict[int, int] = {}
        for part in parts:
            for k, v in part.items():
                codes[k] = codes.get(k, 0) + v
        dt = time.perf_counter() - t0
        print("## 4. Quotas (rafale de 1 000 requêtes sans pause, sans jeton, 4 clients)\n")
        print(f"Durée {dt:.2f} s ({1000 / dt:.0f} req/s demandées) · codes {dict(sorted(codes.items()))} · "
              f"429 = {codes.get(429, 0)} : au-delà de 50 req/s (pointe 100), Traefik refuse avant d'atteindre les services ; "
              f"401 = requêtes admises puis refusées faute de jeton.\n")

        # 5. Plans d'exécution
        print("## 5. Plans d'exécution (EXPLAIN ANALYZE, base chargée)\n")
        cust = buyers[0]
        queries = {
            "Commandes d'un client (onglet Commandes)":
                f"SELECT order_ref, status, total_cents FROM orders.orders WHERE customer_id = '{cust}' ORDER BY created_at DESC LIMIT 20",
            "Commandes par statut (console)":
                "SELECT order_ref FROM orders.orders WHERE status = 'paid' ORDER BY created_at DESC LIMIT 50",
            "Commandes du mois (élagage de partitions)":
                "SELECT count(*) FROM orders.orders WHERE created_at >= date_trunc('month', now())",
            "Paiements d'une commande":
                f"SELECT status FROM payments.payments WHERE order_id = '{await conn.fetchval('SELECT order_id FROM payments.payments LIMIT 1')}'",
            "Dernières alertes temps réel":
                "SELECT * FROM analytics.alerts ORDER BY detected_at DESC LIMIT 20",
        }
        total = await conn.fetchval("SELECT count(*) FROM pg_inherits WHERE inhparent = 'orders.orders'::regclass")
        print("| Requête | Nœud principal | Index utilisé | Partitions lues | Durée (ms) |\n|---|---|---|---|---|")
        for label, q in queries.items():
            plan = [r[0] for r in await conn.fetch(f"EXPLAIN (ANALYZE, BUFFERS) {q}")]
            text = " ".join(plan)
            # Un index par partition (orders_2026_12_status_created_at_idx...) : on garde le nom commun
            idx = sorted({re.sub(r"^orders_(\d{4}_\d{2}|default)_", "", line.split(" using ")[1].split(" on ")[0].strip())
                          for line in plan if " using " in line})
            parts = {m for line in plan for m in re.findall(r" on (?:orders\.)?(orders_(?:\d{4}_\d{2}|default))\b", line)}
            node = plan[0].strip().split("  (")[0]
            dur = next((line.split(":")[1].strip().split()[0] for line in plan if line.startswith("Execution Time")), "?")
            seq = " (parcours séquentiel)" if "Seq Scan" in text and not idx else ""
            lues = f"{len(parts)} / {total}" if parts else "—"
            print(f"| {label} | {node}{seq} | {', '.join(idx) or '—'} | {lues} | {dur} |")
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
