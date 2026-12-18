"""Règles métier de la boutique (services/shop-service), sans base ni services internes.

Entrées : TestClient FastAPI sur app.main (lifespan non lancé, limite de débit lue dans app.security.rate_limit) ; app.state.orders, catalog, inventory et dashboard
remplacés par des doubles de ResilientClient qui renvoient des httpx.Response choisies par le test ; app.state.pool
remplacé par un double (sessions et comptes).
Vérifie : client bloqué par la fraude > 403 PAYMENT_BLOCKED sans appel à la Saga ; commande payée avec la clé
d'idempotence web-<checkout_id> et client créé s'il est inconnu ; traduction des refus de la Saga (402, 409) ; limite de
débit par e-mail (429 + Retry-After) et purge des clés inactives (plus de fuite mémoire) ; suivi et historique qui suivent
next_cursor d'Orders au-delà des 100 dernières commandes ; catalogue en erreur > 502 ; produit inactif > 404 ;
mots de passe scrypt ; ServiceTokenProvider avec Auth arrêté > ApiError 503 au format commun.
Lancement : cd services/shop-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import os
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : aucune route ne vérifie de JWT
import httpx  # noqa: E402
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.security import rate_limit  # noqa: E402
from app.security.passwords import check_password, hash_password  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.errors import ApiError  # noqa: E402
from watchstore_common.service_token import ServiceTokenProvider  # noqa: E402

CID = "11111111-1111-1111-1111-111111111111"


class Fake:
    """Double de ResilientClient : handler(method, url, kw) -> (statut, corps JSON) ; journal des appels."""
    def __init__(self, handler):
        self.handler, self.calls = handler, []

    async def request(self, method, url, *, idempotent, **kw):
        self.calls.append((method, url, kw))
        status, body = self.handler(method, url, kw)
        return httpx.Response(status, json=body)


def _orders(handler=None, customer=200):
    def h(method, url, kw):
        if url == "/v1/customers":
            if method == "GET":
                return (customer, {"customer_id": CID} if customer == 200 else {"code": "NOT_FOUND"})
            return (201, {"customer_id": CID})
        return handler(method, url, kw)
    return Fake(h)


def _body(**extra):
    return {"checkout_id": str(uuid4()), "email": f"{uuid4().hex[:8]}@example.com", "first_name": "Alice", "last_name": "Martin",
            "lines": [{"product_id": "WS-000001", "quantity": 1}],
            "shipping": {"address": "12 rue de la Paix", "postal_code": "75002", "city": "Paris"},
            "payment": {"method": "card", "card_last4": "4242", "card_fingerprint": "a" * 64}, **extra}


class CardPool:
    """Double du pool pour card_guard : table card_failures en mémoire (empreintes refusées)."""
    def __init__(self):
        self.failures: list[str] = []

    async def fetchval(self, sql, fp):
        return self.failures.count(fp)

    def acquire(self):
        pool = self

        class Conn:
            def transaction(self):
                return self

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def execute(self, sql, *a):
                if sql.startswith("INSERT"):
                    pool.failures.append(a[0])
        return Conn()


@pytest.fixture
def client():
    rate_limit._hits.clear()
    main.app.state.dashboard = Fake(lambda m, u, kw: (200, {"blocked": False}))
    main.app.state.pool = CardPool()
    return TestClient(main.app)


def test_carte_refusee_3_fois_bloquee_meme_avec_un_autre_email(client):
    main.app.state.orders = _orders(lambda m, u, kw: (402, {"code": "PAYMENT_REFUSED"}))
    for _ in range(3):
        assert client.post("/api/checkout", json=_body()).status_code == 402
    main.app.state.orders = _orders(lambda m, u, kw: pytest.fail("carte bloquée : ni client ni Saga"))
    r = client.post("/api/checkout", json=_body())                       # nouvel e-mail, même carte
    assert r.status_code == 403 and r.json()["code"] == "CARD_BLOCKED"
    other = _body(payment={"method": "card", "card_last4": "1111", "card_fingerprint": "b" * 64})
    main.app.state.orders = _orders(lambda m, u, kw: (402, {"code": "PAYMENT_REFUSED"}))
    assert client.post("/api/checkout", json=other).status_code == 402   # une autre carte n'est pas bloquée


def test_adresse_de_livraison_obligatoire_et_transmise(client):
    body = _body()
    del body["shipping"]
    assert client.post("/api/checkout", json=body).status_code == 422
    main.app.state.orders = _orders(lambda m, u, kw: (201, {"order_id": str(uuid4()), "order_ref": "R", "status": "paid",
                                                            "total_cents": 1}))
    assert client.post("/api/checkout", json=_body()).status_code == 201
    assert main.app.state.orders.calls[-1][2]["json"]["shipping"]["city"] == "Paris"


def test_client_bloque_par_la_fraude_403_sans_saga(client):
    main.app.state.orders = _orders(lambda m, u, kw: pytest.fail("la Saga ne doit pas être appelée"))
    main.app.state.dashboard = Fake(lambda m, u, kw: (200, {"blocked": True}))
    r = client.post("/api/checkout", json=_body())
    assert r.status_code == 403 and r.json()["code"] == "PAYMENT_BLOCKED"
    assert main.app.state.dashboard.calls[0][1] == f"/v1/fraud/customers/{CID}"


def test_commande_payee_idempotente_et_client_cree(client):
    order = {"order_id": str(uuid4()), "order_ref": "WS-2026-000123", "status": "paid", "total_cents": 129000}
    main.app.state.orders = _orders(lambda m, u, kw: (201, order), customer=404)
    body = _body()
    r = client.post("/api/checkout", json=body)
    assert r.status_code == 201 and r.json() == order
    calls = [(m, u) for m, u, _ in main.app.state.orders.calls]
    assert calls == [("GET", "/v1/customers"), ("POST", "/v1/customers"), ("POST", "/v1/orders")]
    kw = main.app.state.orders.calls[-1][2]
    assert kw["headers"]["Idempotency-Key"] == f"web-{body['checkout_id']}"
    assert kw["json"]["customer_id"] == CID and "card_number" not in kw["json"]["payment"]


@pytest.mark.parametrize("status, body, code", [
    (402, {"code": "PAYMENT_DECLINED"}, "PAYMENT_REFUSED"),
    (409, {"code": "INSUFFICIENT_STOCK"}, "INSUFFICIENT_STOCK"),
    (400, {"code": "BAD"}, "ORDER_ERROR"),
])
def test_refus_de_la_saga_traduits(client, status, body, code):
    main.app.state.orders = _orders(lambda m, u, kw: (status, body))
    r = client.post("/api/checkout", json=_body())
    assert r.json()["code"] == code and r.status_code == (502 if code == "ORDER_ERROR" else status)


def test_limite_par_email_429(client):
    main.app.state.orders = _orders(lambda m, u, kw: (402, {}))
    body = _body()
    # une carte différente à chaque essai : la limite testée ici est celle de l'e-mail, pas celle de la carte
    codes = [client.post("/api/checkout", json={**body, "checkout_id": str(uuid4()), "payment": {
                 "method": "card", "card_last4": "4242", "card_fingerprint": f"{i:064x}"}}).status_code
             for i in range(settings.checkout_per_email_per_10min + 1)]
    assert codes[:-1] == [402] * settings.checkout_per_email_per_10min and codes[-1] == 429


def test_purge_des_cles_inactives(monkeypatch):
    rate_limit._hits.clear()
    rate_limit._hits["login:ip:1.2.3.4"].append(0.0)              # dernière tentative il y a longtemps
    rate_limit._hits["login:ip:5.6.7.8"].append(10_000.0)          # tentative récente
    monkeypatch.setattr(rate_limit, "_last_purge", 0.0)
    rate_limit._purge(10_100.0)
    assert list(rate_limit._hits) == ["login:ip:5.6.7.8"]


def _paged(total: int, ref_at: int):
    """Orders simulé : `total` commandes du client, pages de 100 avec next_cursor ; la référence cherchée à l'index ref_at."""
    orders = [{"order_id": str(uuid4()), "order_ref": "WS-2026-%06d" % (999 if i == ref_at else i), "status": "paid",
               "total_cents": 100, "currency": "EUR", "created_at": "2026-11-01T10:00:00Z"} for i in range(total)]

    def h(method, url, kw):
        if url == "/v1/orders":
            start = int(kw["params"].get("cursor", 0))
            nxt = start + 100
            return (200, {"items": orders[start:nxt], "next_cursor": str(nxt) if nxt < total else None})
        return (200, {"order_ref": "WS-2026-000999", "status": "paid", "lines": [], "history": []})
    return _orders(h)


def test_suivi_au_dela_des_100_dernieres_commandes(client):
    main.app.state.orders = _paged(250, ref_at=180)
    r = client.get("/api/orders/lookup", params={"email": "a@example.com", "ref": " ws-2026-000999 "})
    assert r.status_code == 200 and r.json()["order_ref"] == "WS-2026-000999"
    assert [kw["params"].get("cursor") for m, u, kw in main.app.state.orders.calls if u == "/v1/orders"] == [None, "100"]


def test_suivi_reference_inconnue_404(client):
    main.app.state.orders = _paged(30, ref_at=-1)
    r = client.get("/api/orders/lookup", params={"email": "a@example.com", "ref": "WS-2026-000999"})
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


class Pool:
    async def fetchrow(self, sql, *a):
        return {"account_id": uuid4(), "email": "a@example.com", "first_name": "A", "last_name": "B", "created_at": None}


def test_historique_complet_du_compte(client):
    main.app.state.pool = Pool()
    main.app.state.orders = _paged(250, ref_at=-1)
    client.cookies.set("ws_session", "jeton")
    r = client.get("/api/account/orders")
    assert r.status_code == 200 and len(r.json()["items"]) == 250
    assert set(r.json()["items"][0]) == {"order_id", "order_ref", "status", "total_cents", "currency", "created_at"}


def test_historique_sans_session_401(client):
    main.app.state.pool = type("P", (), {"fetchrow": lambda self, *a: pytest.fail("pas de cookie : pas de requête")})()
    assert client.get("/api/account/orders").json()["code"] == "NOT_SIGNED_IN"


def test_catalogue_en_erreur_502(client):
    main.app.state.catalog = Fake(lambda m, u, kw: (200, {"errors": [{"message": "boom"}]}))
    r = client.get("/api/products")
    assert r.status_code == 502 and r.json()["code"] == "CATALOG_ERROR"


def test_produit_inactif_404_et_disponibilite(client):
    main.app.state.catalog = Fake(lambda m, u, kw: (200, {"data": {"productsByIds": [{"productId": "WS-000001", "status": "INACTIVE"}]}}))
    assert client.get("/api/products/WS-000001").status_code == 404
    main.app.state.catalog = Fake(lambda m, u, kw: (200, {"data": {"productsByIds": [{"productId": "WS-000001", "status": "ACTIVE"}]}}))
    main.app.state.inventory = Fake(lambda m, u, kw: (200, [{"available": 2}, {"available": -1}, {"available": 3}]))
    assert client.get("/api/products/WS-000001").json()["available"] == 5


def test_mots_de_passe_scrypt():
    h = hash_password("un-mot-de-passe-long")
    assert h.startswith("scrypt$") and "un-mot-de-passe" not in h
    assert check_password("un-mot-de-passe-long", h) and not check_password("faux", h)
    assert not check_password("x", "format-inconnu")


async def test_jeton_de_service_auth_arretee_503():
    tokens = ServiceTokenProvider("http://127.0.0.1:9", "svc-web", "cle")       # port fermé : connexion refusée
    with pytest.raises(ApiError) as e:
        await tokens()
    assert e.value.status == 503 and e.value.code == "DEPENDENCY_UNAVAILABLE" and e.value.headers["Retry-After"]
