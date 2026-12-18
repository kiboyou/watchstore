"""PATCH /v1/orders/{id}/status : contrôle d'accès et validation, sans base (repository remplacé par des doubles).

Entrées : TestClient FastAPI sur app.main ; le principal JWT est injecté par dependency_overrides (current_principal),
le contenu de JWT_PUBLIC_KEY_PATH n'est donc jamais lu.
Vérifie : logistics fait avancer le statut (200), transition interdite (409), annulation sans motif (422 REASON_REQUIRED),
statut hors contrat (422 de validation), rôle analyst refusé (403).
"""
import os
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.services import order_service  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.errors import ApiError  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    calls = []

    async def fake_change(conn, order_id, to_status, reason, actor):
        calls.append((to_status, reason, actor))
        if to_status == "delivered":
            raise ApiError(409, "INVALID_STATUS_TRANSITION", "Transition paid -> delivered interdite")
        return "paid"

    async def fake_load(conn, order_id):
        return {"order_id": str(order_id), "status": calls[-1][0] if calls else "paid"}

    class Pool:
        def acquire(self):
            class Ctx:
                async def __aenter__(self_inner):
                    return object()

                async def __aexit__(self_inner, *a):
                    return False
            return Ctx()

    monkeypatch.setattr(order_service.repo, "change_status", fake_change)
    monkeypatch.setattr(order_service.repo, "load_order", fake_load)

    async def no_delivery(conn, order_id, with_code):
        return None
    monkeypatch.setattr(order_service.delivery_repository, "last_for_order", no_delivery)
    main.app.state.pool = Pool()
    role = {"value": "logistics"}
    main.app.dependency_overrides[current_principal] = lambda: Principal("u-1", frozenset({role["value"]}), frozenset())
    yield TestClient(main.app), calls, role
    main.app.dependency_overrides.clear()


def test_logistique_fait_avancer_le_statut(client):
    c, calls, _ = client
    r = c.patch(f"/v1/orders/{uuid4()}/status", json={"to_status": "preparing"})
    assert r.status_code == 200 and r.json()["status"] == "preparing"
    assert calls == [("preparing", "manual_preparing", "u-1")]


def test_transition_interdite_409(client):
    c, _, _ = client
    r = c.patch(f"/v1/orders/{uuid4()}/status", json={"to_status": "delivered"})
    assert r.status_code == 409 and r.json()["code"] == "INVALID_STATUS_TRANSITION"


def test_annulation_sans_motif_422(client):
    c, calls, _ = client
    r = c.patch(f"/v1/orders/{uuid4()}/status", json={"to_status": "cancelled", "reason": "  "})
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"
    assert calls == []


def test_statut_hors_contrat_refuse(client):
    c, _, _ = client
    assert c.patch(f"/v1/orders/{uuid4()}/status", json={"to_status": "paid"}).status_code == 422


def test_analyste_interdit(client):
    c, calls, role = client
    role["value"] = "analyst"
    r = c.patch(f"/v1/orders/{uuid4()}/status", json={"to_status": "preparing"})
    assert r.status_code == 403 and calls == []
