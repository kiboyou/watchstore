"""Livraisons (services/delivery_service.py), sans base : dépôts remplacés par des doubles en mémoire.

Vérifie : attribution d'une commande payée (passage à shipped imposé, code à 4 chiffres), livreur désactivé (409),
commande déjà confiée (409), réattribution après échec ; validation par le livreur : code juste -> livraison et
commande delivered, code faux -> 422 avec essais restants puis 423 et livraison verrouillée au 5e ; livraison d'un autre
livreur -> 404 ; échec sans motif -> 422 ; statuts shipped / delivered refusés à la main avec un message explicite ;
routes : rôle courier exigé pour confirmer, logistics pour attribuer.
"""
import os
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.models.order_status import check_transition  # noqa: E402
from app.services import delivery_service as svc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.errors import ApiError  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

COURIER, OTHER, ORDER = uuid4(), uuid4(), uuid4()


class Ctx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class Conn:
    def __init__(self, db):
        self.db = db

    def transaction(self):
        return Ctx()

    async def fetchrow(self, sql, *args):
        return self.db["order"]


class Pool:
    def __init__(self, db):
        self.conn = Conn(db)

    def acquire(self):
        conn = self.conn

        class A:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return A()


@pytest.fixture
def db(monkeypatch):
    db = {"order": {"order_ref": "WS-2026-000001", "status": "paid"}, "courier": {"name": "Sam", "active": True},
          "last": None, "delivery": None, "status_changes": []}
    r = svc.repo

    async def get_courier(conn, cid):
        return db["courier"]

    async def last_for_order(conn, oid, with_code):
        return db["last"]

    async def insert(conn, oid, ref, cid, code, by):
        db["delivery"] = {"delivery_id": uuid4(), "order_id": oid, "courier_id": cid, "status": "assigned", "code": code,
                          "attempts": 0}
        return db["delivery"]["delivery_id"]

    async def get_delivery(conn, did):
        return dict(db["delivery"])

    async def lock_for_update(conn, did):
        return db["delivery"]

    async def close(conn, did, status, recipient=None, note=None):
        db["delivery"]["status"] = status

    async def wrong_code(conn, did):
        db["delivery"]["attempts"] += 1
        return db["delivery"]["attempts"]

    async def change_status(conn, oid, to, reason, actor, system=None):
        db["status_changes"].append((to, system))
        return "x"

    for name, f in dict(get_courier=get_courier, last_for_order=last_for_order, insert=insert, get_delivery=get_delivery,
                        lock_for_update=lock_for_update, close=close, wrong_code=wrong_code).items():
        monkeypatch.setattr(r, name, f)
    monkeypatch.setattr(svc.order_repository, "change_status", change_status)
    return db


LOGI = Principal("logi", frozenset({"logistics"}), frozenset())


def courier(cid=COURIER):
    return Principal(str(cid), frozenset({"courier"}), frozenset())


async def test_assign_paid_order_ships_it_with_a_code(db):
    d = await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    assert d["status"] == "assigned" and len(d["code"]) == 4 and d["code"].isdigit()
    assert db["status_changes"] == [("shipped", frozenset({"paid", "preparing"}))]


async def test_assign_refused_cases(db):
    db["courier"] = {"name": "Sam", "active": False}
    with pytest.raises(ApiError) as e:
        await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    assert e.value.code == "COURIER_INACTIVE"
    db["courier"] = {"name": "Sam", "active": True}
    db["last"] = {"status": "assigned", "courier_name": "Léo"}
    with pytest.raises(ApiError) as e:
        await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    assert e.value.code == "ALREADY_ASSIGNED"
    db["order"], db["last"] = {"order_ref": "R", "status": "shipped"}, {"status": "failed", "courier_name": "Léo"}
    await svc.assign(Pool(db), ORDER, COURIER, LOGI)                       # réattribution après échec
    assert db["status_changes"] == []                                     # la commande reste shipped
    db["order"] = {"order_ref": "R", "status": "delivered"}
    db["last"] = {"status": "delivered", "courier_name": "Léo"}
    with pytest.raises(ApiError) as e:
        await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    assert e.value.code == "NOT_ASSIGNABLE"


async def test_courier_confirms_with_the_customer_code(db):
    await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    code = db["delivery"]["code"]
    wrong = "0000" if code != "0000" else "1111"
    with pytest.raises(ApiError) as e:
        await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": wrong}, courier())
    assert e.value.status == 422 and "Encore 4 essais" in e.value.message
    with pytest.raises(ApiError) as e:
        await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": code}, courier(OTHER))
    assert e.value.status == 404                                          # pas la livraison de ce livreur
    d = await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": code, "recipient_name": "Mme Martin"}, courier())
    assert d["status"] == "delivered" and db["status_changes"][-1] == ("delivered", frozenset({"shipped"}))
    with pytest.raises(ApiError) as e:
        await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": code}, courier())
    assert e.value.code == "NOT_OPEN"


async def test_five_wrong_codes_lock_the_delivery(db):
    await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    wrong = "0000" if db["delivery"]["code"] != "0000" else "1111"
    for _ in range(4):
        with pytest.raises(ApiError):
            await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": wrong}, courier())
    with pytest.raises(ApiError) as e:
        await svc.confirm(Pool(db), db["delivery"]["delivery_id"], {"code": wrong}, courier())
    assert e.value.status == 423 and db["delivery"]["status"] == "locked"
    assert ("delivered", frozenset({"shipped"})) not in db["status_changes"]


async def test_fail_needs_a_reason(db):
    await svc.assign(Pool(db), ORDER, COURIER, LOGI)
    with pytest.raises(ApiError) as e:
        await svc.fail(Pool(db), db["delivery"]["delivery_id"], " ", courier())
    assert e.value.code == "REASON_REQUIRED"
    d = await svc.fail(Pool(db), db["delivery"]["delivery_id"], "client absent", courier())
    assert d["status"] == "failed"


def test_manual_shipping_and_delivery_are_refused_with_a_hint():
    for src, dst, hint in [("preparing", "shipped", "livreur"), ("shipped", "delivered", "code du client")]:
        with pytest.raises(ApiError) as e:
            check_transition(src, dst)
        assert e.value.status == 409 and hint in e.value.message


def test_routes_check_roles():
    c = TestClient(main.app)
    try:
        main.app.dependency_overrides[current_principal] = lambda: LOGI
        r = c.post(f"/v1/deliveries/{uuid4()}/confirm", json={"code": "1234"})
        assert r.status_code == 403                                       # seul le livreur valide
        main.app.dependency_overrides[current_principal] = lambda: courier()
        r = c.post("/v1/deliveries", json={"order_id": str(uuid4()), "courier_id": str(uuid4())})
        assert r.status_code == 403                                       # le livreur n'attribue pas
        r = c.post(f"/v1/deliveries/{uuid4()}/confirm", json={"code": "12a4"})
        assert r.status_code == 422                                       # 4 chiffres exigés
    finally:
        main.app.dependency_overrides.clear()
