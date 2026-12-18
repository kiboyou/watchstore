"""Le jeton émis par Auth est accepté par la bibliothèque commune de TOUS les services Python,
et contient le minimum (aucune donnée sensible).

Tests unitaires sans base ni Redis : une paire de clés RSA est générée en mémoire, Redis est simulé (FakeRedis).
Couvre : TokenIssuer + JwtVerifier (libs/python), 401 sans jeton ou jeton expiré, bcrypt et compatibilité $2y$ (PHP),
limitation des tentatives (LoginRateLimiter) et clé de limitation sur l'IP réelle du client derrière Traefik
(X-Forwarded-For lu grâce à FORWARDED_ALLOW_IPS de compose.yaml). Lancement : cd services/auth-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q."""
from pathlib import Path

import jwt
import pytest
from app.security.passwords import hash_secret, verify_secret
from app.security.ratelimit import LoginRateLimiter
from app.security.tokens import TokenIssuer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.requests import Request
from watchstore_common.errors import ApiError
from watchstore_common.security import JwtVerifier


@pytest.fixture(scope="module")
def keys():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return priv, pub


def _request(token: str | None) -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request({"type": "http", "method": "GET", "path": "/v1/orders", "headers": headers, "query_string": b""})


def test_jeton_accepte_par_les_autres_services(keys):
    priv, pub = keys
    t = TokenIssuer(priv, "k1", 900).issue("u-1", ["analyst"])
    p = JwtVerifier(pub)(_request(t["access_token"]))
    assert p.sub == "u-1" and p.roles == frozenset({"analyst"})
    claims = jwt.decode(t["access_token"], options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == 900 and "email" not in claims


def test_jeton_absent_ou_expire_401(keys):
    priv, pub = keys
    with pytest.raises(ApiError) as e:
        JwtVerifier(pub)(_request(None))
    assert e.value.status == 401
    expired = TokenIssuer(priv, "k1", -10).issue("u-1", ["admin"])["access_token"]
    with pytest.raises(ApiError) as e:
        JwtVerifier(pub)(_request(expired))
    assert e.value.status == 401 and e.value.message == "expired_token"


def test_bcrypt_et_compatibilite_php():
    h = hash_secret("un-mot-de-passe-long")
    assert h.startswith("$2b$") and verify_secret("un-mot-de-passe-long", h)
    assert verify_secret("un-mot-de-passe-long", "$2y$" + h[4:])     # empreinte au format PHP
    assert not verify_secret("faux", h)


class FakeRedis:
    def __init__(self):
        self.d = {}

    async def incr(self, k):
        self.d[k] = self.d.get(k, 0) + 1
        return self.d[k]

    async def expire(self, k, s):
        return True


async def test_limitation_des_tentatives():
    lim = LoginRateLimiter(FakeRedis(), 3, 60)
    assert [await lim.allow("a@b.fr|1.2.3.4") for _ in range(4)] == [True, True, True, False]


class _Limiter:
    """Retient la clé de limitation reçue et refuse : la route s'arrête au 429, sans base."""
    def __init__(self):
        self.keys = []

    async def allow(self, key):
        self.keys.append(key)
        return False


def test_limite_de_connexion_sur_l_ip_reelle_derriere_traefik():
    # Même réglage que compose.yaml, appliqué comme le fait uvicorn --proxy-headers (ProxyHeadersMiddleware).
    import yaml
    from app import main
    from fastapi.testclient import TestClient
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    compose = yaml.safe_load((Path(__file__).parents[1] / "compose.yaml").read_text())
    allowed = compose["services"]["auth"]["environment"]["FORWARDED_ALLOW_IPS"]
    main.app.state.limiter = _Limiter()
    client = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts=allowed))
    r = client.post("/v1/auth/login", json={"email": "A@b.fr", "password": "x"}, headers={"X-Forwarded-For": "203.0.113.7"})
    assert r.status_code == 429 and r.json()["code"] == "TOO_MANY_ATTEMPTS"
    assert main.app.state.limiter.keys == ["a@b.fr|203.0.113.7"]      # et non l'IP de Traefik
