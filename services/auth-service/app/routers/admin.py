"""Routes /v1/admin/* (rôle admin, middleware Traefik api-chain) : comptes, rôles, comptes techniques, refus de connexion.

Entrées : corps JSON et paramètres de chemin ; principal admin vérifié par require_role("admin") (401/403 sinon).
Sorties : JSON de services/admin_service.py ou du dépôt (listes) ; 201 à la création, 204 à la suppression et au
changement de mot de passe.
"""
from fastapi import APIRouter, Request, Response
from watchstore_common.security import Principal, require_role

from ..services import admin_service

router = APIRouter()


@router.post("/v1/admin/users", status_code=201)
async def create_user(body: dict, request: Request, admin: Principal = require_role("admin", "logistics")):
    # logistics : comptes livreurs seulement (contrôlé dans admin_service.create_user)
    return await admin_service.create_user(request.app.state.store, body, admin)


@router.post("/v1/admin/roles")
async def set_role(body: dict, request: Request, admin: Principal = require_role("admin")):
    return await admin_service.set_role(request.app.state.store, body, admin)


@router.get("/v1/admin/users")
async def list_users(request: Request, _: Principal = require_role("admin")):
    return await request.app.state.store.list_users()


@router.patch("/v1/admin/users/{user_id}")
async def update_user(user_id: str, body: dict, request: Request, admin: Principal = require_role("admin")):
    return await admin_service.update_user(request.app.state.store, user_id, body, admin)


@router.delete("/v1/admin/users/{user_id}", status_code=204)
async def delete_user(user_id: str, request: Request, admin: Principal = require_role("admin")):
    await admin_service.delete_user(request.app.state.store, user_id, admin)
    return Response(status_code=204)


@router.post("/v1/admin/users/{user_id}/password", status_code=204)
async def reset_password(user_id: str, body: dict, request: Request, admin: Principal = require_role("admin")):
    await admin_service.reset_password(request.app.state.store, user_id, body, admin)
    return Response(status_code=204)


@router.get("/v1/admin/roles")
async def list_roles(request: Request, _: Principal = require_role("admin")):
    return await request.app.state.store.list_roles()


@router.get("/v1/admin/clients")
async def list_clients(request: Request, _: Principal = require_role("admin")):
    """Comptes techniques (service à service) et leurs scopes ; la clé n'est jamais renvoyée."""
    return await request.app.state.store.list_clients()


@router.get("/v1/admin/denials")
async def list_denials(request: Request, limit: int = 50, _: Principal = require_role("admin")):
    """Derniers échecs de connexion (401 bad_credentials de /v1/auth/login), écrits dans auth.access_denials.

    Les refus 401/403 de la vérification des jetons (libs/python security.py, PHP, Traefik) n'y sont pas : ils sont
    journalisés « access_denied » (category=audit) et consultables dans le journal d'audit du service Logs (/v1/audit)."""
    return await request.app.state.store.list_denials(max(1, min(limit, 200)))
