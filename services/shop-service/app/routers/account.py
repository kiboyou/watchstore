"""Routes des comptes clients : POST /api/account/register|login|logout, GET /api/account/me, GET /api/account/orders.

Entrées : corps Register / Login (schemas/account.py), cookie ws_session. Inscription et connexion passent d'abord par
la limite de débit (security/rate_limit.py).
Sorties : JSON de services/account_service.py ; cookie de session posé (register, login) ou effacé (logout, 204).
"""
from fastapi import APIRouter, Cookie, Request, Response

from ..schemas.account import Login, Register
from ..security.rate_limit import limit
from ..services import account_service

router = APIRouter()


@router.post("/api/account/register", status_code=201)
async def register(body: Register, request: Request, response: Response):
    limit(request, str(body.email), "register")
    return await account_service.register(request.app.state, body, response)


@router.post("/api/account/login")
async def login(body: Login, request: Request, response: Response):
    limit(request, str(body.email), "login")
    return await account_service.login(request.app.state, body, response)


@router.post("/api/account/logout", status_code=204)
async def logout(request: Request, response: Response, ws_session: str | None = Cookie(None)):
    await account_service.logout(request.app.state, response, ws_session)


@router.get("/api/account/me")
async def me(request: Request, ws_session: str | None = Cookie(None)):
    return await account_service.me(request.app.state, ws_session)


@router.get("/api/account/orders")
async def my_orders(request: Request, ws_session: str | None = Cookie(None)):
    return await account_service.my_orders(request.app.state, ws_session)
