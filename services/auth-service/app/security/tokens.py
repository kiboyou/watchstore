"""Émission des jetons (ADR-013). Seul ce service possède la clé PRIVÉE ; tous les autres vérifient
avec la clé publique (libs/python/security.py en Python, libs/php/JwtVerifier en PHP).
Le jeton ne contient aucune donnée sensible : sub, roles, scopes, exp.

Entrées : clé privée PEM (secrets/jwt_private.pem), identifiant de clé (kid=watchstore-key-1), durée (900 s par défaut).
Sorties : TokenIssuer.issue() > {access_token, token_type="Bearer", expires_in} ; claims iss=watchstore-auth,
aud=["watchstore"], sub, roles et scopes triés, iat, exp, jti aléatoire. new_refresh_token() > 64 caractères hexadécimaux
(le service n'en stocke que l'empreinte SHA-256). Créé par main.py (lifespan), utilisé par services/auth_service.py ; testé par tests/test_auth_unit.py."""
import secrets
import time

import jwt


class TokenIssuer:
    def __init__(self, private_key_pem: str, key_id: str, ttl_seconds: int):
        self.key, self.kid, self.ttl = private_key_pem, key_id, ttl_seconds

    def issue(self, sub: str, roles: list[str], scopes: list[str] | None = None) -> dict:
        now = int(time.time())
        claims = {"iss": "watchstore-auth", "aud": ["watchstore"], "sub": sub, "roles": sorted(roles),
                  "scopes": sorted(scopes or []), "iat": now, "exp": now + self.ttl, "jti": secrets.token_hex(8)}
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})
        return {"access_token": token, "token_type": "Bearer", "expires_in": self.ttl}


def new_refresh_token() -> str:
    return secrets.token_hex(32)
