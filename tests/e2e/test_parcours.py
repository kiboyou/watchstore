"""Parcours de bout en bout sur la pile lancée (make up). Ce sont les preuves demandées par le sujet.

Lancé par : make test-e2e (pytest -q tests/e2e, sur la machine) et par le job CI e2e après make up.
Entrées : GATEWAY_URL (défaut http://localhost:8080), DEMO_PASSWORD (comptes <rôle>@watchstore.local créés par seed-auth),
SVC_WEB_API_KEY (compte technique svc-web). Produit WS-000002 du catalogue d'exemple (seed-catalog).
Vérifie : 401 sans jeton ou jeton invalide, 403 pour analyst sur POST /v1/orders, 200 en lecture, Saga payée (201, paid),
paiement refusé par la carte 0000 (402, payment_failed, stock identique), idempotence (même Idempotency-Key, en-tête
Idempotent-Replayed: true, même order_id). Effets de bord : crée un client e2e-xxxxxx et des commandes réelles.
"""
import os
import uuid

import httpx
import pytest

GW = os.environ.get("GATEWAY_URL", "http://localhost:8080")
PWD = os.environ.get("DEMO_PASSWORD", "changeme-12-caracteres")


def login(role: str) -> dict:
    r = httpx.post(f"{GW}/v1/auth/login", json={"email": f"{role}@watchstore.local", "password": PWD})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def service_token() -> dict:
    r = httpx.post(f"{GW}/v1/auth/token", json={"client_id": "svc-web", "api_key": os.environ.get("SVC_WEB_API_KEY", "changeme")})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_sans_jeton_401():
    assert httpx.get(f"{GW}/v1/orders").status_code == 401


def test_jeton_invalide_401():
    assert httpx.get(f"{GW}/v1/orders", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_analyst_ne_cree_pas_de_commande_403():
    r = httpx.post(f"{GW}/v1/orders", headers={**login("analyst"), "Idempotency-Key": "e2e-forbidden-1"},
                   json={"customer_id": str(uuid.uuid4()), "lines": [{"product_id": "WS-000002", "quantity": 1}], "payment": {"method": "card"}})
    assert r.status_code == 403


def test_analyst_lit_les_commandes_200():
    assert httpx.get(f"{GW}/v1/orders", headers=login("analyst")).status_code == 200


@pytest.fixture(scope="module")
def customer():
    h = service_token()
    r = httpx.post(f"{GW}/v1/customers", headers=h, json={"email": f"e2e-{uuid.uuid4().hex[:6]}@example.com", "first_name": "E2E", "last_name": "Test"})
    return r.json()["customer_id"]


def _order(customer, last4, key):
    return httpx.post(f"{GW}/v1/orders", headers={**service_token(), "Idempotency-Key": key}, timeout=10,
                      json={"customer_id": customer, "lines": [{"product_id": "WS-000002", "quantity": 1}],
                            "payment": {"method": "card", "card_last4": last4}})


def test_commande_payee_201(customer):
    r = _order(customer, "4242", f"e2e-ok-{uuid.uuid4()}")
    assert r.status_code == 201 and r.json()["status"] == "paid"


def _quantities(product_id):
    """Quantités par entrepôt, sans le compteur version (incrémenté par la réservation puis la libération)."""
    rows = httpx.get(f"{GW}/v1/inventory/{product_id}", headers=login("admin")).json()
    return {r["warehouse_id"]: (r["on_hand"], r["reserved"], r["available"]) for r in rows}


def test_paiement_refuse_stock_rendu_402(customer):
    stock_before = _quantities("WS-000002")
    r = _order(customer, "0000", f"e2e-ko-{uuid.uuid4()}")
    assert r.status_code == 402 and r.json()["status"] == "payment_failed"
    assert _quantities("WS-000002") == stock_before


def test_idempotence_meme_cle_meme_commande(customer):
    key = f"e2e-idem-{uuid.uuid4()}"
    a, b = _order(customer, "4242", key), _order(customer, "4242", key)
    # Rejeu : même code et même corps que la première réponse, signalé par l'en-tête Idempotent-Replayed
    assert b.status_code == a.status_code == 201 and b.headers.get("Idempotent-Replayed") == "true"
    assert a.json()["order_id"] == b.json()["order_id"]
