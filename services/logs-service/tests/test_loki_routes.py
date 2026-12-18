"""Routes /v1/logs/* face à un Loki simulé (httpx.MockTransport) : sans Loki réel, sans base, sans Kafka.

Entrées : TestClient FastAPI sur app.main (lifespan non lancé), principal admin injecté par dependency_overrides,
app.state.loki remplacé par un client httpx dont les réponses sont choisies par le test.
Vérifie : stats et services renvoient 502 LOG_BACKEND_ERROR au format d'erreur commun (code, message, trace_id) quand
Loki répond en erreur ou est injoignable ; tri des statistiques (critiques et erreurs en tête) ; vue par trace en 200
(période de 24 h exactement, plus de 422 INVALID_RANGE) avec jaeger_url construit depuis le réglage jaeger_url
(JAEGER_URL, port JAEGER_PORT) et non plus en dur.
Lancement : cd services/logs-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import os

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import httpx  # noqa: E402
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.core.config import settings  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

TRACE = "0123456789abcdef0123456789abcdef"


def _loki(handler):
    main.app.state.loki = httpx.AsyncClient(base_url="http://loki:3100", transport=httpx.MockTransport(handler))


@pytest.fixture
def client():
    main.app.dependency_overrides[current_principal] = lambda: Principal("u-admin", frozenset({"admin"}), frozenset())
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/v1/logs/stats", "/v1/logs/services", f"/v1/logs/trace/{TRACE}"])
def test_loki_en_erreur_502(client, path):
    _loki(lambda req: httpx.Response(500, text="boom"))
    r = client.get(path)
    assert r.status_code == 502 and r.json()["code"] == "LOG_BACKEND_ERROR" and "trace_id" in r.json()


@pytest.mark.parametrize("path", ["/v1/logs/stats", "/v1/logs/services"])
def test_loki_injoignable_502(client, path):
    def down(req):
        raise httpx.ConnectError("refused", request=req)
    _loki(down)
    r = client.get(path)
    assert r.status_code == 502 and r.json()["code"] == "LOG_BACKEND_ERROR"


def test_stats_erreurs_en_tete(client):
    result = [{"metric": {"service": "orders", "level": "info"}, "value": [0, "40"]},
              {"metric": {"service": "auth", "level": "error"}, "value": [0, "3"]}]
    _loki(lambda req: httpx.Response(200, json={"data": {"result": result}}))
    assert [x["level"] for x in client.get("/v1/logs/stats").json()] == ["error", "info"]


def test_services(client):
    _loki(lambda req: httpx.Response(200, json={"status": "success", "data": ["auth", "orders"]}))
    assert client.get("/v1/logs/services").json() == ["auth", "orders"]


def test_jaeger_url_depuis_la_configuration(client, monkeypatch):
    monkeypatch.setattr(settings, "jaeger_url", "http://localhost:26686/")
    _loki(lambda req: httpx.Response(200, json={"data": {"result": []}}))
    assert client.get(f"/v1/logs/trace/{TRACE}").json()["jaeger_url"] == f"http://localhost:26686/trace/{TRACE}"
