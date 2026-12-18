"""Tests unitaires de la Saga avec des doubles : paiement refusé => stock rendu ; idempotence ; réconciliation.

Aucun réseau ni base : FakeClient remplace les ResilientClient (catalog, inventory, payments), FakePool le pool asyncpg
(verrou consultatif simulé) et la fixture env remplace les fonctions de app.repositories.order_repository (transitions, réponses figées
et identifiants mémorisés sont enregistrés en mémoire pour les assertions).
Couvre aussi les 4xx inattendus d'Inventory ou de Payments (502 UNEXPECTED_RESPONSE, compensation) et la machine à
états des changements manuels (repository.check_transition).
Lancement : cd services/orders-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
"""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.repositories import order_repository as repository
from app.schemas.contract_models import CreateOrderRequest
from app.services import saga as saga_mod
from watchstore_common.errors import ApiError


class FakeResp(SimpleNamespace):
    def json(self):
        return self.body


def resp(status_code, body=None):
    return FakeResp(status_code=status_code, body=body or {})


class FakeClient:
    """routes : {(méthode, préfixe d'URL): réponse | exception | callable}. La route la plus longue gagne."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    async def request(self, method, url, **kw):
        self.calls.append((method, url))
        for (m, prefix), r in sorted(self.routes.items(), key=lambda kv: -len(kv[0][1])):
            if m == method and url.startswith(prefix):
                if isinstance(r, Exception):
                    raise r
                return r(url) if callable(r) else r
        raise AssertionError(f"{method} {url}")


class FakeConn:
    async def fetchval(self, sql, *a):
        return self.lock if "advisory_lock" in sql else None

    async def execute(self, *a):
        return None


class FakePool:
    def __init__(self, lock=True):
        self.conn = FakeConn()
        self.conn.lock = lock

    def acquire(self):
        conn = self.conn

        class Ctx:
            async def __aenter__(self_inner):
                return conn

            async def __aexit__(self_inner, *a):
                return False
        return Ctx()


DOWN = ApiError(503, "DEPENDENCY_UNAVAILABLE", "inventory ne répond pas")
PRODUCTS = resp(200, {"data": {"productsByIds": [
    {"productId": "WS-000001", "name": "Vauclair Héritage 40", "status": "ACTIVE", "currentPrice": {"cents": 129000}}]}})


def order_request(last4="4242"):
    return CreateOrderRequest.model_validate({"customer_id": str(uuid4()), "lines": [{"product_id": "WS-000001", "quantity": 1}],
                                              "payment": {"method": "card", "card_last4": last4}})


@pytest.fixture
def env(monkeypatch):
    """Doubles du repository : état de la clé d'idempotence et transitions enregistrées."""
    st = SimpleNamespace(oid=uuid4(), seen=None, transitions=[], saved=[], attached=[], conflict=False, stale=[])

    async def fake_find(conn, key):
        return st.seen

    async def fake_create(conn, **kw):
        if st.conflict:
            raise repository.IdempotencyConflict(kw["idem_key"])
        return {"order_id": st.oid}

    async def fake_transition(conn, order_id, status, reason, **kw):
        st.transitions.append((status, reason, kw.get("response_code"), kw.get("only_from")))
        return kw.get("error") or {"order_id": str(order_id), "status": status}

    async def fake_save(conn, order_id, code, body):
        st.saved.append((code, body))

    async def fake_attach(conn, order_id, **ids):
        st.attached.append(ids)

    async def fake_load(conn, order_id):
        return {"order_id": str(order_id), "status": "pending"}

    async def fake_lines(conn, order_id):
        return [{"product_id": "WS-000001", "quantity": 1}]

    async def fake_stale(conn, older_than_s, limit):
        return st.stale

    for name, fn in {"find_by_idempotency_key": fake_find, "create_pending_order": fake_create, "transition": fake_transition,
                     "save_response": fake_save, "attach_ids": fake_attach, "load_order": fake_load,
                     "order_lines": fake_lines, "stale_pending_orders": fake_stale}.items():
        monkeypatch.setattr(saga_mod.repo, name, fn)
    return st


def make_saga(inventory_routes, payments_routes, pool=None):
    catalog = FakeClient({("POST", "/v1/catalog/graphql"): PRODUCTS})
    inventory, payments = FakeClient(inventory_routes), FakeClient(payments_routes)
    return saga_mod.OrderSaga(pool or FakePool(), catalog, inventory, payments), inventory, payments


RESA = str(uuid4())
PAY = str(uuid4())


# ---- Saga -----------------------------------------------------------------------------------------------------

async def test_paiement_refuse_rend_le_stock(env):
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(201, {"reservation_id": RESA})},
                                {("POST", "/v1/payments"): resp(402, {"refusal_reason": "AMOUNT_OVER_LIMIT"})})
    result = await s.run("idem-key-0001", order_request("0000"))
    assert result.http_status == 402 and not result.replayed
    assert any(url.endswith("/release") for _, url in inventory.calls)
    assert [t[0] for t in env.transitions] == ["payment_failed"]
    assert env.transitions[0][3] == ("pending",)          # finalisation uniquement depuis pending


async def test_paiement_accepte_confirme_et_fige_201(env):
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(201, {"reservation_id": RESA})},
                                {("POST", "/v1/payments"): resp(201, {"payment_id": PAY, "status": "captured"})})
    result = await s.run("idem-key-0002", order_request())
    assert result.http_status == 201 and result.body["status"] == "paid"
    assert env.transitions == [("paid", "payment_captured", 201, ("pending",))]
    assert any(url.endswith("/confirm") for _, url in inventory.calls)


async def test_confirm_en_echec_apres_paiement_renvoie_202(env):
    s, _, _ = make_saga({("POST", "/v1/reservations"): resp(201, {"reservation_id": RESA}),
                         ("POST", f"/v1/reservations/{RESA}/confirm"): DOWN},
                        {("POST", "/v1/payments"): resp(201, {"payment_id": PAY, "status": "captured"})})
    result = await s.run("idem-key-0003", order_request())
    assert result.http_status == 202
    assert env.transitions == []                          # la commande reste pending pour la réconciliation
    assert env.saved and env.saved[0][0] == 202
    assert str(env.attached[0]["payment_id"]) == PAY


async def test_stock_insuffisant_fige_l_erreur(env):
    s, _, _ = make_saga({("POST", "/v1/reservations"): resp(409)}, {})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0004", order_request())
    assert e.value.code == "INSUFFICIENT_STOCK"
    status, _, code, _ = env.transitions[0]
    assert (status, code) == ("cancelled", 409)



async def test_4xx_inattendu_du_stock_annule_proprement(env):
    """403 de scope, 422... : pas de reservation_id à lire ; commande cancelled et 502 figé au lieu d'une 500."""
    s, _, payments = make_saga({("POST", "/v1/reservations"): resp(403, {"code": "FORBIDDEN"})}, {})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0010", order_request())
    assert (e.value.status, e.value.code) == (502, "UNEXPECTED_RESPONSE")
    assert env.transitions[0][:3] == ("cancelled", "inventory_unexpected_response", 502)
    assert payments.calls == []                           # aucun paiement tenté


async def test_4xx_inattendu_du_paiement_compense(env):
    """422 du Paiement : rien n'est débité ; la réservation est rendue et la commande passe payment_failed (502 figé)."""
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(201, {"reservation_id": RESA}),
                                 ("POST", f"/v1/reservations/{RESA}/release"): resp(200, {"status": "released"})},
                                {("POST", "/v1/payments"): resp(422, {"code": "VALIDATION_FAILED"})})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0011", order_request())
    assert (e.value.status, e.value.code) == (502, "UNEXPECTED_RESPONSE")
    assert ("POST", f"/v1/reservations/{RESA}/release") in inventory.calls
    assert env.transitions[0][:3] == ("payment_failed", "payment_unexpected_response", 502)


# ---- Idempotence ----------------------------------------------------------------------------------------------

def _seen(req, code, body):
    import hashlib
    return {"request_hash": hashlib.sha256(req.model_dump_json().encode()).hexdigest(), "order_id": uuid4(),
            "response_code": code, "response_body": None if body is None else json.dumps(body)}


async def test_rejeu_renvoie_code_et_corps_d_origine(env):
    req = order_request()
    env.seen = _seen(req, 402, {"status": "payment_failed"})
    s, inventory, _ = make_saga({}, {})
    result = await s.run("idem-key-0005", req)
    assert (result.http_status, result.body, result.replayed) == (402, {"status": "payment_failed"}, True)
    assert inventory.calls == []                          # aucune nouvelle réservation


async def test_rejeu_d_une_erreur_409(env):
    req = order_request()
    env.seen = _seen(req, 409, {"code": "INSUFFICIENT_STOCK", "message": "x", "trace_id": "none"})
    s, _, _ = make_saga({}, {})
    result = await s.run("idem-key-0006", req)
    assert result.http_status == 409 and result.body["code"] == "INSUFFICIENT_STOCK"


async def test_requete_en_cours_renvoie_409(env):
    req = order_request()
    env.seen = _seen(req, 202, None)
    s, _, _ = make_saga({}, {})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0007", req)
    assert (e.value.status, e.value.code) == (409, "IDEMPOTENCY_IN_PROGRESS")
    assert "Retry-After" in e.value.headers


async def test_cle_reutilisee_avec_un_autre_corps(env):
    env.seen = _seen(order_request("1111"), 201, {})
    s, _, _ = make_saga({}, {})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0008", order_request("2222"))
    assert e.value.code == "IDEMPOTENCY_KEY_REUSED"


async def test_requete_concurrente_meme_cle(env, monkeypatch):
    """La seconde requête perd la course sur la clé primaire : 409 propre au lieu d'une 500."""
    req = order_request()
    env.conflict = True
    calls = {"n": 0}

    async def find_after_conflict(conn, key):
        calls["n"] += 1
        return None if calls["n"] == 1 else _seen(req, 202, None)
    monkeypatch.setattr(saga_mod.repo, "find_by_idempotency_key", find_after_conflict)
    s, inventory, _ = make_saga({}, {})
    with pytest.raises(ApiError) as e:
        await s.run("idem-key-0009", req)
    assert e.value.code == "IDEMPOTENCY_IN_PROGRESS"
    assert inventory.calls == []


# ---- Réconciliation -------------------------------------------------------------------------------------------

def payments_of(*items):
    return {("GET", "/v1/payments"): resp(200, {"items": list(items)})}


async def test_reconcile_paiement_capture_confirme_et_passe_paid(env):
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(200, {"reservation_id": RESA, "status": "active"}),
                                 ("POST", f"/v1/reservations/{RESA}/confirm"): resp(200, {"status": "confirmed"})},
                                payments_of({"payment_id": PAY, "status": "captured"}))
    assert await s.reconcile(uuid4()) == "paid"
    assert env.transitions == [("paid", "reconciled_payment_captured", 201, ("pending",))]


async def test_reconcile_reservation_expiree_annule_et_signale_le_remboursement(env):
    s, _, _ = make_saga({("POST", "/v1/reservations"): resp(200, {"reservation_id": RESA, "status": "expired"}),
                         ("POST", f"/v1/reservations/{RESA}/confirm"): resp(200, {"status": "expired"})},
                        payments_of({"payment_id": PAY, "status": "captured"}))
    assert await s.reconcile(uuid4()) == "cancelled_refund_required"
    assert env.transitions[0][0] == "cancelled"


async def test_reconcile_paiement_refuse_libere(env):
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(200, {"reservation_id": RESA, "status": "active"}),
                                 ("POST", f"/v1/reservations/{RESA}/release"): resp(200, {"status": "released"})},
                                payments_of({"payment_id": PAY, "status": "refused", "refusal_reason": "AMOUNT_OVER_LIMIT"}))
    assert await s.reconcile(uuid4()) == "payment_failed"
    assert env.transitions == [("payment_failed", "AMOUNT_OVER_LIMIT", 402, ("pending",))]
    assert ("POST", f"/v1/reservations/{RESA}/release") in inventory.calls


async def test_reconcile_sans_paiement_libere_et_payment_failed(env):
    s, inventory, _ = make_saga({("POST", "/v1/reservations"): resp(201, {"reservation_id": RESA, "status": "active"}),
                                 ("POST", f"/v1/reservations/{RESA}/release"): resp(200, {"status": "released"})},
                                payments_of())
    assert await s.reconcile(uuid4()) == "payment_failed"
    assert env.transitions[0][:3] == ("payment_failed", "payment_missing", 503)


async def test_reconcile_paiement_injoignable_ne_conclut_rien(env):
    s, _, _ = make_saga({}, {("GET", "/v1/payments"): DOWN})
    with pytest.raises(ApiError):
        await s.reconcile(uuid4())
    assert env.transitions == []


async def test_reconcile_pending_continue_apres_une_erreur(env):
    env.stale = [uuid4(), uuid4()]
    s, _, _ = make_saga({("POST", "/v1/reservations"): resp(200, {"reservation_id": RESA, "status": "active"}),
                         ("POST", f"/v1/reservations/{RESA}/confirm"): resp(200, {"status": "confirmed"})},
                        {("GET", "/v1/payments"): _sequence(DOWN, resp(200, {"items": [{"payment_id": PAY, "status": "captured"}]}))})
    assert await s.reconcile_pending(120, 50) == 1
    assert [t[0] for t in env.transitions] == ["paid"]


async def test_reconcile_pending_sans_verrou_ne_fait_rien(env):
    env.stale = [uuid4()]
    s, _, payments = make_saga({}, {}, pool=FakePool(lock=False))
    assert await s.reconcile_pending(120, 50) == 0
    assert payments.calls == []


def _sequence(*responses):
    it = iter(responses)

    def next_response(url):
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r
    return next_response


# ---- Machine à états des changements manuels ------------------------------------------------------------------

@pytest.mark.parametrize("src,dst", [("paid", "preparing"), ("paid", "cancelled"), ("preparing", "cancelled")])
def test_transitions_autorisees(src, dst):
    repository.check_transition(src, dst)


@pytest.mark.parametrize("src,dst", [("pending", "preparing"), ("pending", "cancelled"), ("paid", "shipped"),
                                     ("shipped", "cancelled"), ("delivered", "shipped"), ("cancelled", "preparing"),
                                     ("payment_failed", "preparing"), ("preparing", "preparing"),
                                     # expédition et livraison passent par un livreur, jamais à la main
                                     ("preparing", "shipped"), ("shipped", "delivered")])
def test_transitions_interdites(src, dst):
    with pytest.raises(ApiError) as e:
        repository.check_transition(src, dst)
    assert (e.value.status, e.value.code) == (409, "INVALID_STATUS_TRANSITION")
