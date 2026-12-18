"""POST /v1/reservations : deux requêtes simultanées avec la même Idempotency-Key (sans base : connexion factice).

Entrées : TestClient FastAPI sur app.main ; principal injecté par dependency_overrides (svc-orders, scope
inventory:reserve) ; la connexion factice simule la course : la clé est absente à la première lecture, l'INSERT
échoue sur la contrainte UNIQUE reservations_idem_key_key (l'autre requête a validé entre-temps).
Vérifie : 200 et la réservation déjà enregistrée au lieu d'une 500, aucune ligne réservée par la requête perdante ;
une autre violation d'unicité n'est pas masquée.
"""
import os
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import asyncpg  # noqa: E402
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.repositories import stock_repository  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

WINNER = uuid4()


class Conn:
    def __init__(self, constraint):
        self.constraint, self.reads, self.executed = constraint, 0, []

    async def fetchrow(self, sql, *a):
        self.reads += 1
        return None if self.reads == 1 else {"reservation_id": WINNER, "status": "active"}

    async def fetchval(self, sql, *a):
        exc = asyncpg.UniqueViolationError("duplicate key value violates unique constraint")
        exc.constraint_name = self.constraint
        raise exc

    async def execute(self, *a):
        self.executed.append(a)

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
        self.conn = conn

    def acquire(self):
        return _Ctx(self.conn)


@pytest.fixture
def client():
    main.app.dependency_overrides[current_principal] = lambda: Principal(
        "svc-orders", frozenset({"service_account"}), frozenset({"inventory:reserve"}))
    yield TestClient(main.app, raise_server_exceptions=False)
    main.app.dependency_overrides.clear()


BODY = {"order_id": str(uuid4()), "lines": [{"product_id": "WS-000001", "quantity": 1}]}


def test_meme_cle_simultanee_rejoue_la_reservation(client):
    conn = Conn(stock_repository.IDEM_CONSTRAINT)
    main.app.state.pool = Pool(conn)
    r = client.post("/v1/reservations", json=BODY, headers={"Idempotency-Key": "resa-concurrente"})
    assert r.status_code == 200
    assert r.json() == {"reservation_id": str(WINNER), "status": "active"}
    assert conn.executed == []                                  # rien n'est réservé par la requête perdante


def test_autre_violation_d_unicite_non_masquee(client):
    main.app.state.pool = Pool(Conn("autre_contrainte"))
    assert client.post("/v1/reservations", json=BODY, headers={"Idempotency-Key": "resa-autre"}).status_code == 500
