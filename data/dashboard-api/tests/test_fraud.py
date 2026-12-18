"""GET /v1/fraud/customers/{customer_id} : règle de blocage lue par la boutique, sans base (pool remplacé par un double).

Entrées : TestClient FastAPI sur app.main (lifespan non lancé) ; principal injecté par dependency_overrides (svc-web,
scope fraud:read) ; app.state.pool renvoie les alertes choisies par le test.
Vérifie : client sans alerte non bloqué ; au moins une alerte fraud_* critique > blocked et blocked_until = dernière
alerte critique + FRAUD_BLOCK_MINUTES ; une alerte warning seule ne bloque pas ; la durée passée à la requête SQL est
FRAUD_BLOCK_MINUTES ; 403 pour un compte technique sans le scope fraud:read et pour le rôle analyst.
Lancement : cd data/dashboard-api && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import os
from datetime import UTC, datetime, timedelta

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé : le principal est injecté
import pytest  # noqa: E402
from app import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from watchstore_common.security import Principal, current_principal  # noqa: E402

NOW = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


def _alert(severity: str, minutes_ago: int) -> dict:
    return {"alert_type": "fraud_repeated_refusals", "severity": severity, "message": "3 refus en 10 min",
            "detected_at": NOW - timedelta(minutes=minutes_ago)}


class Pool:
    def __init__(self, rows):
        self.rows, self.args = rows, None

    async def fetch(self, sql, *a):
        self.args = a
        return self.rows


@pytest.fixture
def client():
    who = {"roles": {"service_account"}, "scopes": {"fraud:read"}}
    main.app.dependency_overrides[current_principal] = lambda: Principal("svc:svc-web", frozenset(who["roles"]), frozenset(who["scopes"]))
    yield TestClient(main.app), who
    main.app.dependency_overrides.clear()


def test_client_sans_alerte_non_bloque(client):
    c, _ = client
    main.app.state.pool = Pool([])
    assert c.get("/v1/fraud/customers/c-1").json() == {"customer_id": "c-1", "blocked": False, "blocked_until": None, "alerts": []}
    assert main.app.state.pool.args == ("c-1", main.settings.fraud_block_minutes)


def test_alerte_critique_bloque_jusqu_a_la_fin_du_delai(client):
    c, _ = client
    main.app.state.pool = Pool([_alert("warning", 1), _alert("critical", 5), _alert("critical", 12)])
    body = c.get("/v1/fraud/customers/c-1").json()
    until = NOW - timedelta(minutes=5) + timedelta(minutes=main.settings.fraud_block_minutes)
    assert body["blocked"] is True and datetime.fromisoformat(body["blocked_until"]) == until
    assert len(body["alerts"]) == 3


def test_alerte_warning_seule_ne_bloque_pas(client):
    c, _ = client
    main.app.state.pool = Pool([_alert("warning", 1)])
    assert c.get("/v1/fraud/customers/c-1").json()["blocked"] is False


def test_scope_fraud_read_exige(client):
    c, who = client
    main.app.state.pool = Pool([])
    who["scopes"] = {"orders:create"}
    assert c.get("/v1/fraud/customers/c-1").status_code == 403
    who["roles"], who["scopes"] = {"analyst"}, set()
    assert c.get("/v1/fraud/customers/c-1").status_code == 403
