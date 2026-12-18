"""POST /v1/payments : validation du corps et requête simultanée avec la même Idempotency-Key (sans base).

Entrées : TestClient FastAPI sur app.main ; principal injecté par dependency_overrides (svc-orders, scope
payments:charge) ; une connexion factice simule la course : clé absente à la première lecture, INSERT ... ON CONFLICT
DO NOTHING qui ne renvoie rien (l'autre requête a validé entre-temps), puis lecture du paiement enregistré.
Vérifie : champ manquant ou invalide -> 422 VALIDATION_FAILED au format {code, message, trace_id} sans accès à la base ;
requête perdante -> paiement déjà enregistré (200 capturé, 402 refusé), sans second événement outbox ; paiement simulé
accepté -> 201 avec provider=simulation.
"""
import os
from datetime import UTC, datetime
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import pytest  # noqa: E402
from app import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

ORDER = str(uuid4())
BODY = {"order_id": ORDER, "amount_cents": 129000, "method": "card", "card_last4": "4242", "customer_id": str(uuid4())}


def stored(status):
    return {"payment_id": uuid4(), "order_id": ORDER, "amount_cents": 129000, "currency": "EUR", "method": "card",
            "status": status, "refusal_reason": "CARD_DECLINED_TEST" if status == "refused" else None,
            "provider": "simulation", "created_at": datetime(2026, 11, 5, tzinfo=UTC)}


class Conn:
    """race=True : l'INSERT perd la course (ON CONFLICT DO NOTHING ne renvoie aucune ligne)."""

    def __init__(self, race, winner=None):
        self.race, self.winner, self.reads, self.outbox = race, winner, 0, []

    async def fetchrow(self, sql, *a):
        if sql.startswith("INSERT"):
            return None if self.race else {"payment_id": uuid4(), "created_at": datetime(2026, 11, 5, tzinfo=UTC)}
        self.reads += 1
        return None if self.reads == 1 else self.winner

    async def execute(self, sql, *a):
        self.outbox.append(sql)

    def transaction(self):
        return _Ctx(None)


class _Ctx:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, *a):
        return False


class Pool:
    def __init__(self, conn):
        self.conn, self.acquired = conn, 0

    def acquire(self):
        self.acquired += 1
        return _Ctx(self.conn)


@pytest.fixture
def client():
    main.app.state.stripe = None
    main.app.dependency_overrides[current_principal] = lambda: Principal(
        "svc-orders", frozenset({"service_account"}), frozenset({"payments:charge"}))
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize("change,field,what", [({"order_id": None}, "order_id", "manquant"),
                                               ({"amount_cents": None}, "amount_cents", "manquant"),
                                               ({"method": None}, "method", "manquant"),
                                               ({"method": "cheque"}, "method", "invalide"),
                                               ({"amount_cents": 0}, "amount_cents", "invalide")])
def test_corps_invalide_422(client, change, field, what):
    main.app.state.pool = pool = Pool(Conn(race=False))
    body = {k: v for k, v in {**BODY, **change}.items() if v is not None}
    r = client.post("/v1/payments", json=body, headers={"Idempotency-Key": "pay-invalide"})
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_FAILED" and field in r.json()["message"] and what in r.json()["message"]
    assert set(r.json()) == {"code", "message", "trace_id"} and pool.acquired == 0


@pytest.mark.parametrize("status,code", [("captured", 200), ("refused", 402)])
def test_meme_cle_simultanee_rejoue_le_paiement(client, status, code):
    winner = stored(status)
    conn = Conn(race=True, winner=winner)
    main.app.state.pool = Pool(conn)
    r = client.post("/v1/payments", json=BODY, headers={"Idempotency-Key": f"pay-{ORDER}"})
    assert r.status_code == code and r.json()["payment_id"] == str(winner["payment_id"])
    assert conn.outbox == []                                    # un seul événement : celui de la requête gagnante


def test_paiement_simule_accepte_201(client):
    conn = Conn(race=False)
    main.app.state.pool = Pool(conn)
    r = client.post("/v1/payments", json=BODY, headers={"Idempotency-Key": "pay-accepte"})
    assert r.status_code == 201 and r.json()["status"] == "captured" and r.json()["provider"] == "simulation"
    assert len(conn.outbox) == 1
