"""Comptes clients facultatifs, séparés des comptes de la console : inscription, connexion, session, historique.

Entrées : app.state (pool PostgreSQL, client orders), corps Register / Login, cookie ws_session, réponse HTTP (cookie).
Sorties : profil public {email, first_name, last_name, created_at} ; historique {items} ; ApiError 401 BAD_CREDENTIALS,
401 NOT_SIGNED_IN, 409 EMAIL_TAKEN.
Règles : mot de passe scrypt ; session = jeton aléatoire en cookie HttpOnly SameSite=Lax (SESSION_DAYS jours), seule son
empreinte SHA-256 est stockée ; l'historique reprend toutes les commandes passées avec le même e-mail, même en invité.
"""
import logging
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import asyncpg
from fastapi import Response
from watchstore_common.errors import ApiError
from watchstore_common.logs import log

from ..clients.orders_client import customer_orders, find_customer
from ..core.config import settings
from ..repositories import account_repository as accounts
from ..schemas.account import Login, Register
from ..security.passwords import check_password, hash_password, token_hash

logger = logging.getLogger("shop")
COOKIE = "ws_session"


async def open_session(state, response: Response, account_id: UUID) -> None:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=settings.session_days)
    await accounts.insert_session(state.pool, token_hash(token), account_id, expires)
    response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/")


async def current_account(state, session: str | None) -> asyncpg.Record | None:
    if not session:
        return None
    return await accounts.find_by_session(state.pool, token_hash(session))


def public(acc: asyncpg.Record) -> dict:
    return {"email": acc["email"], "first_name": acc["first_name"], "last_name": acc["last_name"], "created_at": acc["created_at"]}


async def register(state, body: Register, response: Response) -> dict:
    try:
        acc = await accounts.insert_account(state.pool, str(body.email).lower(), hash_password(body.password),
                                            body.first_name.strip(), body.last_name.strip())
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "EMAIL_TAKEN", "Un compte existe déjà avec cet e-mail : connectez-vous") from None
    await open_session(state, response, acc["account_id"])
    log(logger, logging.INFO, "account_created")
    return public(acc)


async def login(state, body: Login, response: Response) -> dict:
    acc = await accounts.find_by_email(state.pool, str(body.email).lower())
    if acc is None or not check_password(body.password, acc["password_hash"]):
        raise ApiError(401, "BAD_CREDENTIALS", "E-mail ou mot de passe incorrect")
    await open_session(state, response, acc["account_id"])
    return public(acc)


async def logout(state, response: Response, session: str | None) -> None:
    if session:
        await accounts.delete_session(state.pool, token_hash(session))
    response.delete_cookie(COOKIE, path="/")


async def me(state, session: str | None) -> dict:
    acc = await current_account(state, session)
    if acc is None:
        raise ApiError(401, "NOT_SIGNED_IN", "Non connecté")
    return public(acc)


async def my_orders(state, session: str | None) -> dict:
    acc = await current_account(state, session)
    if acc is None:
        raise ApiError(401, "NOT_SIGNED_IN", "Non connecté")
    cid = await find_customer(state.orders, acc["email"])
    if cid is None:
        return {"items": []}
    return {"items": [{k: o[k] for k in ("order_id", "order_ref", "status", "total_cents", "currency", "created_at")}
                      async for o in customer_orders(state.orders, cid)]}
