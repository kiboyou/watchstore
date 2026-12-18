"""Générateur de trafic de démonstration : sessions de navigation (Kafka clickstream) et commandes (API).

Les commandes passent par la VRAIE API derrière la gateway, avec le compte technique svc-web :
tout ce que l'écran affiche ensuite vient donc du parcours réel (API > outbox > Debezium > Kafka > Spark Streaming).
- le catalogue est lu dans l'API GraphQL (toutes les montres actives), les moins chères se vendent plus souvent ;
- 160 clients fictifs réalistes (customers.py), dont des habitués qui reviennent ;
- une session regarde 1 à 4 montres, en met une au panier, et passe commande 55 % du temps (sinon panier abandonné) ;
- une commande sur cinq ajoute un bracelet ; paiement carte, PayPal ou virement. Payments refuse seul au-delà de 5 000 €.
Option --burst WS-000001 : rafale de ventes sur une référence, pour déclencher l'alerte de rupture en démo.
Option --declined : carte de test 0000, tous les paiements sont refusés (démo de la compensation Saga).

Lancé par : make demo (--rate 2), make demo-rupture (--rate 3 --burst WS-000001), make demo-refus (--rate 1 --declined),
ou par défaut (CMD de l'image, 1 session/s) avec docker compose --profile stream --profile demo up -d traffic-generator.
Entrées : GATEWAY_URL (http://traefik:8080), SVC_WEB_API_KEY (compte technique svc-web, scope orders:create),
ANALYTICS_DSN (rôle backup_ro, lecture de orders.customers), KAFKA_BOOTSTRAP (kafka:9092 par défaut).
Sorties : événements product_view / add_to_cart / checkout_started dans watchstore.clickstream.v1 (enveloppe commune,
clé = session_id) ; POST /v1/customers et POST /v1/orders (Idempotency-Key gen-<session>) via Traefik.
Limite de débit de Traefik (gateway/traefik/dynamic.yml, 50/s, pointe 100) : un 429 est attendu puis rejoué (post()),
par exemple pendant la création des 160 clients au premier lancement ; une réponse non JSON n'arrête pas la démo.
"""
import argparse
import asyncio
import json
import math
import os
import random
import time
import uuid
from datetime import datetime, timezone

import asyncpg
import httpx
from confluent_kafka import Producer
from customers import customers

GATEWAY = os.environ.get("GATEWAY_URL", "http://traefik:8080")
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")
CATALOG = "query { products(filter: { status: ACTIVE }, first: 100) { edges { node { productId category currentPrice { cents } } } } }"
producer = Producer({"bootstrap.servers": KAFKA_BOOTSTRAP, "enable.idempotence": True})


def post(client, url: str, **kwargs) -> httpx.Response:
    """POST via la gateway ; sur 429 (limite de débit de Traefik), attend Retry-After (1 s par défaut) et rejoue.
    Sans risque pour les commandes : l'Idempotency-Key fait d'un rejeu la même commande."""
    for _ in range(30):
        r = client.post(url, **kwargs)
        if r.status_code != 429:
            return r
        try:
            time.sleep(max(float(r.headers.get("Retry-After", 1)), 0.2))
        except ValueError:
            time.sleep(1)
    return r


def body(r: httpx.Response) -> dict:
    """Corps JSON, ou {} si la réponse n'en est pas (page d'erreur de la gateway, 429 en texte...)."""
    try:
        data = r.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def token() -> str:
    r = post(httpx, f"{GATEWAY}/v1/auth/token", json={"client_id": "svc-web", "api_key": os.environ["SVC_WEB_API_KEY"]})
    r.raise_for_status()
    return r.json()["access_token"]


def click(session: str, event_type: str, **payload) -> None:
    env = {"event_id": str(uuid.uuid4()), "event_type": event_type, "event_time": datetime.now(timezone.utc).isoformat(),
           "source": "web", "schema_version": 1, "trace_id": None, "payload": {"session_id": session, **payload}}
    producer.produce("watchstore.clickstream.v1", key=session, value=json.dumps(env))


def catalog(client: httpx.Client, headers: dict) -> list[dict]:
    r = post(client, f"{GATEWAY}/v1/catalog/graphql", headers=headers, json={"query": CATALOG})
    r.raise_for_status()
    items = [e["node"] for e in r.json()["data"]["products"]["edges"]]
    for p in items:   # popularité : inverse de la racine du prix (une G-Shock part plus souvent qu'une Tudor)
        p["weight"] = 1 / math.sqrt(max(p["currentPrice"]["cents"], 1000) / 100)
    return items


async def _known_ids() -> dict[str, str]:
    dsn = os.environ.get("ANALYTICS_DSN")
    if not dsn:
        return {}
    conn = await asyncpg.connect(dsn)
    try:
        return {r["email"]: str(r["customer_id"]) for r in await conn.fetch("SELECT email, customer_id FROM orders.customers")}
    finally:
        await conn.close()


def customer_pool(client: httpx.Client, headers: dict) -> list[str]:
    """Crée les clients absents (POST /v1/customers) ; ceux qui existent déjà sont retrouvés en lecture seule."""
    known = asyncio.run(_known_ids())
    ids = []
    for c in customers():
        if c["email"] in known:
            ids.append(known[c["email"]])
            continue
        r = post(client, f"{GATEWAY}/v1/customers", headers=headers, json=c)
        if r.status_code == 201:
            ids.append(r.json()["customer_id"])
        else:
            print("client non créé", c["email"], r.status_code, flush=True)
    print(f"{len(ids)} clients prêts", flush=True)
    return ids


STREETS = ["rue de la République", "avenue Jean Jaurès", "boulevard Voltaire", "rue Victor Hugo", "place du Marché",
           "rue des Écoles", "avenue de la Gare", "rue Pasteur", "allée des Tilleuls", "quai de la Seine"]
CITIES = [("75011", "Paris"), ("69003", "Lyon"), ("13006", "Marseille"), ("33000", "Bordeaux"), ("59000", "Lille"),
          ("31000", "Toulouse"), ("44000", "Nantes"), ("67000", "Strasbourg"), ("92100", "Boulogne-Billancourt")]


def shipping() -> dict:
    """Adresse de livraison fictive (les livreurs de la console en ont besoin)."""
    postal_code, city = random.choice(CITIES)
    return {"address": f"{random.randint(1, 120)} {random.choice(STREETS)}", "postal_code": postal_code, "city": city}


def payment(declined: bool) -> dict:
    if declined:
        return {"method": "card", "card_last4": "0000"}
    method = random.choices(["card", "paypal", "transfer"], [78, 17, 5])[0]
    return {"method": method, "card_last4": f"{random.randint(1, 9999):04d}"} if method == "card" else {"method": method}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=1.0, help="sessions par seconde")
    ap.add_argument("--burst", help="product_id à vendre en rafale (démo rupture)")
    ap.add_argument("--declined", action="store_true", help="carte de test 0000 : paiements refusés (démo Saga)")
    a = ap.parse_args()
    with httpx.Client(timeout=20) as client:   # la saga enchaîne 4 appels : large sur une machine chargée
        headers = {"Authorization": f"Bearer {token()}"}
        products, loaded = catalog(client, headers), time.time()
        pool = customer_pool(client, headers)
        regulars = pool[: len(pool) // 5]   # un client sur cinq revient souvent
        while True:
            if time.time() - loaded > 600:   # nouvelles montres ou prix changés : relu toutes les 10 min
                products, loaded = catalog(client, headers), time.time()
            watches = [p for p in products if p["category"] != "BRACELET"]
            straps = [p for p in products if p["category"] == "BRACELET"]
            session = str(uuid.uuid4())
            viewed = random.choices(watches, [p["weight"] for p in watches], k=random.randint(1, 4))
            for p in viewed:
                click(session, "product_view", product_id=p["productId"])
            pick = next((p for p in watches if p["productId"] == a.burst), None) if a.burst else viewed[-1]
            pick = pick or viewed[-1]
            click(session, "add_to_cart", product_id=pick["productId"], price_cents=pick["currentPrice"]["cents"], quantity=1)
            if a.burst or random.random() < 0.55:   # sinon : panier abandonné (détecté par Spark Streaming)
                lines = [{"product_id": pick["productId"], "quantity": 1}]
                if straps and random.random() < 0.2:
                    lines.append({"product_id": random.choice(straps)["productId"], "quantity": random.choice([1, 1, 2])})
                click(session, "checkout_started", product_id=pick["productId"])
                buyer = random.choice(regulars) if regulars and random.random() < 0.4 else random.choice(pool)
                try:
                    r = post(client, f"{GATEWAY}/v1/orders", headers={**headers, "Idempotency-Key": f"gen-{session}"},
                                json={"customer_id": buyer, "lines": lines, "shipping": shipping(),
                                      "payment": payment(a.declined)})
                except httpx.HTTPError as exc:   # une commande perdue ne doit pas arrêter la démo
                    print("erreur", type(exc).__name__, flush=True)
                else:
                    b = body(r)
                    print(r.status_code, b.get("order_ref") or b.get("code") or r.text[:80], flush=True)
                    if r.status_code == 401:
                        headers = {"Authorization": f"Bearer {token()}"}
            producer.poll(0)
            time.sleep(1 / a.rate)


if __name__ == "__main__":
    main()
