"""Connexion des comptes et émission des jetons (POST /v1/auth/login, /token, /refresh, GET /v1/auth/me).

Entrées : état de l'application (state.store = UserStore, state.issuer = TokenIssuer, state.limiter = LoginRateLimiter,
posés par le lifespan de main.py), corps JSON des requêtes, IP du client.
Sorties : dictionnaires JSON (couple jeton d'accès + refresh token, jeton de compte technique, profil) ; ApiError 401 / 429.
Règles : 5 tentatives de connexion par minute et par email + IP (429 TOO_MANY_ATTEMPTS) ; même message d'erreur que le
compte existe ou non ; refresh token à usage unique. Chaque événement de sécurité est journalisé avec category="audit".
"""
import logging

from watchstore_common.errors import ApiError
from watchstore_common.logs import log
from watchstore_common.security import Principal

from ..core.config import settings
from ..security.passwords import fingerprint, verify_secret
from ..security.tokens import new_refresh_token

logger = logging.getLogger("auth")


async def _with_refresh(state, user_id, roles: list[str]) -> dict:
    token = new_refresh_token()
    await state.store.store_refresh(user_id, fingerprint(token), settings.refresh_ttl_seconds)
    return {**state.issuer.issue(str(user_id), roles), "refresh_token": token}


async def login(state, body: dict, client_host: str) -> dict:
    email = str(body.get("email", "")).lower()
    if not await state.limiter.allow(f"{email}|{client_host}"):
        log(logger, logging.WARNING, "login_rate_limited", category="audit", user_sub=email)
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Trop de tentatives, réessayez plus tard")
    user = await state.store.find_active_by_email(email)
    # Même message que l'email existe ou non : on ne révèle pas quels comptes existent.
    if user is None or not verify_secret(str(body.get("password", "")), user["password_hash"]):
        await state.store.log_denial(email or None, 401, "POST", "/v1/auth/login", "bad_credentials")
        log(logger, logging.WARNING, "login_failed", category="audit", user_sub=email or None, http_code=401)
        raise ApiError(401, "UNAUTHENTICATED", "Identifiants invalides")
    await state.store.touch_login(user["user_id"])
    log(logger, logging.INFO, "login_succeeded", category="audit", user_sub=str(user["user_id"]))
    return await _with_refresh(state, user["user_id"], user["roles"])


async def service_token(state, body: dict) -> dict:
    client = await state.store.find_service_client(str(body.get("client_id", "")))
    if client is None or not verify_secret(str(body.get("api_key", "")), client["api_key_hash"]):
        log(logger, logging.WARNING, "service_token_refused", category="audit", user_sub=body.get("client_id"), http_code=401)
        raise ApiError(401, "UNAUTHENTICATED", "Client inconnu ou clé invalide")
    return state.issuer.issue(f"svc:{body['client_id']}", ["service_account"], list(client["allowed_scopes"]))


async def refresh(state, body: dict) -> dict:
    user_id = await state.store.consume_refresh(fingerprint(str(body.get("refresh_token", ""))))
    if user_id is None:
        raise ApiError(401, "UNAUTHENTICATED", "Refresh token invalide, expiré ou révoqué")
    return await _with_refresh(state, user_id, await state.store.roles(user_id))


async def me(state, principal: Principal) -> dict:
    # Comptes humains : profil complet (en-tête du front) ; comptes techniques : sub et rôles seulement
    user = await state.store.get_user(principal.sub) if len(principal.sub) == 36 else None
    return {"sub": principal.sub, "roles": sorted(principal.roles),
            **({k: user[k] for k in ("email", "display_name", "created_at", "last_login_at")} if user else {})}
