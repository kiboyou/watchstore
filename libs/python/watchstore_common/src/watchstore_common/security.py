"""Autorisation RBAC (ADR-013).

La gateway a déjà vérifié signature et expiration (401). Chaque service revérifie le jeton
avec la clé PUBLIQUE (défense en profondeur, aucun appel réseau) puis contrôle le rôle (403).
Usage :  @router.get(..., dependencies=[require_role("analyst", "admin")])

JwtVerifier : RS256, iss=watchstore-auth, aud=watchstore, claims exp, sub et roles obligatoires ; renvoie un Principal
(sub, roles, scopes). Refus : 401 missing_token / expired_token / invalid_token, 403 role_not_allowed / scope_missing ;
chaque refus est journalisé « access_denied » avec category="audit" (journal d'audit du service Logs).
verifier est initialisé par app_factory.create_app ; current_principal et require_role(*rôles, scope=...) sont des
dépendances FastAPI. Le scope n'est exigé que d'un compte technique (rôle service_account).
"""
import logging
from dataclasses import dataclass

import jwt
from fastapi import Depends, Request

from .errors import ApiError
from .logs import log

_logger = logging.getLogger("security")


@dataclass(frozen=True)
class Principal:
    sub: str
    roles: frozenset[str]
    scopes: frozenset[str]


class JwtVerifier:
    def __init__(self, public_key_pem: str, issuer: str = "watchstore-auth", audience: str = "watchstore"):
        self.key, self.issuer, self.audience = public_key_pem, issuer, audience

    def __call__(self, request: Request) -> Principal:
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            self._deny(request, 401, "missing_token")
        try:
            claims = jwt.decode(header[7:], self.key, algorithms=["RS256"], issuer=self.issuer,
                                audience=self.audience, options={"require": ["exp", "sub", "roles"]})
        except jwt.ExpiredSignatureError:
            self._deny(request, 401, "expired_token")
        except jwt.PyJWTError:
            self._deny(request, 401, "invalid_token")
        return Principal(claims["sub"], frozenset(claims.get("roles", [])), frozenset(claims.get("scopes", [])))

    @staticmethod
    def _deny(request: Request, code: int, reason: str, sub: str | None = None):
        log(_logger, logging.WARNING, "access_denied", category="audit", http_code=code, reason=reason, user_sub=sub,
            method=request.method, path=request.url.path)
        raise ApiError(code, "UNAUTHENTICATED" if code == 401 else "FORBIDDEN", reason)


verifier: JwtVerifier | None = None  # initialisé au démarrage du service


def current_principal(request: Request) -> Principal:
    assert verifier is not None, "security.verifier non initialisé"
    return verifier(request)


def require_role(*roles: str, scope: str | None = None):
    """Moindre droit : refus si aucun rôle ne correspond ; un compte technique doit aussi avoir le scope."""
    allowed = frozenset(roles)

    def _check(request: Request, p: Principal = Depends(current_principal)) -> Principal:
        if not (p.roles & allowed):
            JwtVerifier._deny(request, 403, "role_not_allowed", p.sub)
        if "service_account" in p.roles and scope and scope not in p.scopes:
            JwtVerifier._deny(request, 403, "scope_missing", p.sub)
        return p

    return Depends(_check)
