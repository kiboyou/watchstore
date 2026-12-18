"""GET /v1/payments/{id} et GET /v1/payments?order_id= : sans base (pool remplacé par un double).

Entrées : TestClient FastAPI sur app.main ; principal injecté par dependency_overrides (svc-orders, scope payments:charge).
La ligne factice PAYMENT a les colonnes de PAYMENT_COLS (provider compris).
Vérifie : lecture d'un paiement avec provider, sans card_last4 ni idem_key, 404 NOT_FOUND, 422 sur identifiant invalide, liste des
paiements d'une commande, 403 pour le rôle analyst et pour un compte technique sans scope.
"""
import os
from datetime import UTC, datetime
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import pytest  # noqa: E402
from app import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

PAYMENT = {"payment_id": uuid4(), "order_id": uuid4(), "amount_cents": 129000, "currency": "EUR", "method": "card",
           "status": "captured", "refusal_reason": None, "provider": "simulation", "created_at": datetime(2026, 10, 29, tzinfo=UTC)}


class Pool:
    def __init__(self, rows):
        self.rows, self.sql = rows, []

    async def fetchrow(self, sql, *a):
        self.sql.append(sql)
        return next((r for r in self.rows if r["payment_id"] == a[0]), None)

    async def fetch(self, sql, *a):
        self.sql.append(sql)
        return [r for r in self.rows if r["order_id"] == a[0]]


@pytest.fixture
def client():
    main.app.state.pool = Pool([PAYMENT])
    who = {"roles": {"service_account"}, "scopes": {"payments:charge"}}
    main.app.dependency_overrides[current_principal] = lambda: Principal("svc-orders", frozenset(who["roles"]), frozenset(who["scopes"]))
    yield TestClient(main.app), who
    main.app.dependency_overrides.clear()


def test_lire_un_paiement(client):
    c, _ = client
    r = c.get(f"/v1/payments/{PAYMENT['payment_id']}")
    assert r.status_code == 200
    assert r.json()["status"] == "captured" and r.json()["payment_id"] == str(PAYMENT["payment_id"])
    assert r.json()["provider"] == "simulation"
    assert "card_last4" not in r.json() and "idem_key" not in r.json()


def test_paiement_inconnu_404(client):
    c, _ = client
    r = c.get(f"/v1/payments/{uuid4()}")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


def test_identifiant_invalide_422(client):
    c, _ = client
    assert c.get("/v1/payments/pas-un-uuid").status_code == 422


def test_paiements_d_une_commande(client):
    c, _ = client
    assert len(c.get("/v1/payments", params={"order_id": str(PAYMENT["order_id"])}).json()["items"]) == 1
    assert c.get("/v1/payments", params={"order_id": str(uuid4())}).json() == {"items": []}


def test_analyste_interdit(client):
    c, who = client
    who["roles"] = {"analyst"}
    assert c.get(f"/v1/payments/{PAYMENT['payment_id']}").status_code == 403


def test_compte_technique_sans_scope_interdit(client):
    c, who = client
    who["scopes"] = set()
    assert c.get(f"/v1/payments/{PAYMENT['payment_id']}").status_code == 403
