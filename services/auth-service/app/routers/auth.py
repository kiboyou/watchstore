"""Routes /v1/auth/* (contrat contracts/openapi/auth.v1.yaml).

Entrées : login, token, refresh (publiques via Traefik, middleware rate-limit seulement) ; verify (appelé par Traefik
ForwardAuth) ; me (jeton). IP réelle du client lue par uvicorn dans X-Forwarded-For (FORWARDED_ALLOW_IPS de compose.yaml).
Sorties : JSON de services/auth_service.py ; verify répond 200 avec les en-têtes X-User-Sub et X-User-Roles.
"""
from fastapi import APIRouter, Depends, Request, Response
from watchstore_common.security import Principal, current_principal

from ..services import auth_service

router = APIRouter()


@router.post("/v1/auth/login")
async def login(body: dict, request: Request):
    return await auth_service.login(request.app.state, body, request.client.host if request.client else "-")


@router.post("/v1/auth/token")
async def service_token(body: dict, request: Request):
    return await auth_service.service_token(request.app.state, body)


@router.post("/v1/auth/refresh")
async def refresh(body: dict, request: Request):
    return await auth_service.refresh(request.app.state, body)


@router.get("/v1/auth/verify")
async def verify(principal: Principal = Depends(current_principal)):
    """Appelé par Traefik (ForwardAuth). Un refus 401 est journalisé par la bibliothèque commune."""
    return Response(status_code=200, headers={"X-User-Sub": principal.sub, "X-User-Roles": ",".join(sorted(principal.roles))})


@router.get("/v1/auth/me")
async def me(request: Request, principal: Principal = Depends(current_principal)):
    return await auth_service.me(request.app.state, principal)
