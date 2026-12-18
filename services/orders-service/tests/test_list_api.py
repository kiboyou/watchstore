"""GET /v1/orders : filtres et pagination par curseur, sans base (pool remplacé par un double qui trie en Python).

Entrées : TestClient FastAPI sur app.main ; principal injecté par dependency_overrides (rôle analyst).
Vérifie : parcours complet en pages de 2 sans doublon ni oubli (même created_at départagé par order_id), next_cursor
null sur la dernière page, customer_id et curseur transmis à la requête SQL, 422 INVALID_CURSOR sur un curseur illisible.
"""
import os
from datetime import UTC, datetime
from uuid import UUID, uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import pytest  # noqa: E402
from app import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

T1, T2 = datetime(2026, 11, 1, 10, tzinfo=UTC), datetime(2026, 11, 2, 10, tzinfo=UTC)
ROWS = [{"order_id": uuid4(), "order_ref": f"WS-2026-00000{i}", "customer_name": "Léa Martin", "status": "paid",
         "total_cents": 129000, "currency": "EUR", "created_at": t} for i, t in enumerate([T1, T1, T2, T2, T2])]


class Pool:
    """Reproduit le WHERE (curseur) et l'ORDER BY created_at DESC, order_id DESC de list_orders."""

    def __init__(self):
        self.args = []

    async def fetch(self, sql, status, limit, from_, customer_id, after_at, after_id):
        self.args.append((customer_id, after_at, after_id))
        rows = sorted(ROWS, key=lambda r: (r["created_at"], r["order_id"]), reverse=True)
        if after_at is not None:
            rows = [r for r in rows if (r["created_at"], r["order_id"]) < (after_at, after_id)]
        return rows[:limit]


@pytest.fixture
def client():
    main.app.state.pool = Pool()
    main.app.dependency_overrides[current_principal] = lambda: Principal("u-1", frozenset({"analyst"}), frozenset())
    yield TestClient(main.app), main.app.state.pool
    main.app.dependency_overrides.clear()


def test_parcours_complet_par_curseur(client):
    c, pool = client
    seen, cursor, pages = [], None, 0
    while True:
        r = c.get("/v1/orders", params={"limit": 2, **({"cursor": cursor} if cursor else {})})
        assert r.status_code == 200
        seen += [it["order_id"] for it in r.json()["items"]]
        pages, cursor = pages + 1, r.json()["next_cursor"]
        if cursor is None:
            break
    assert pages == 3 and len(seen) == len(set(seen)) == len(ROWS)
    assert [UUID(x) for x in seen] == [r["order_id"] for r in sorted(ROWS, key=lambda r: (r["created_at"], r["order_id"]), reverse=True)]


def test_derniere_page_sans_curseur(client):
    c, _ = client
    assert c.get("/v1/orders", params={"limit": 100}).json()["next_cursor"] is None


def test_customer_id_et_curseur_transmis(client):
    c, pool = client
    cid = uuid4()
    first = c.get("/v1/orders", params={"limit": 1, "customer_id": str(cid)}).json()
    c.get("/v1/orders", params={"limit": 1, "customer_id": str(cid), "cursor": first["next_cursor"]})
    assert pool.args[0] == (cid, None, None)
    assert pool.args[1][0] == cid and pool.args[1][2] == UUID(first["items"][0]["order_id"])


def test_curseur_illisible_422(client):
    c, _ = client
    r = c.get("/v1/orders", params={"cursor": "pas-un-curseur"})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_CURSOR"
