"""Administration des comptes, des rôles et des comptes techniques (routes /v1/admin/*, rôle admin ; la logistique
peut seulement créer des comptes livreurs, rôle courier seul).

Entrées : dépôt UserStore (state.store), corps JSON, principal de l'administrateur qui agit.
Sorties : dictionnaires et listes JSON ; ApiError 403 FORBIDDEN, 404 NOT_FOUND, 409 SELF_LOCKOUT ou EMAIL_TAKEN,
422 VALIDATION_FAILED.
Règles : mot de passe de 12 caractères minimum ; rôles dans ROLES ; garde-fou SELF_LOCKOUT : un admin ne peut ni retirer
son rôle admin, ni désactiver ni supprimer son propre compte. Chaque action est journalisée avec category="audit".
"""
import logging

import asyncpg
from watchstore_common.errors import ApiError
from watchstore_common.logs import log
from watchstore_common.security import Principal

from ..security.passwords import hash_secret

logger = logging.getLogger("auth")
ROLES = {"admin", "catalog_manager", "analyst", "logistics", "courier", "service_account"}


async def create_user(store, body: dict, admin: Principal) -> dict:
    if len(str(body.get("password", ""))) < 12:
        raise ApiError(422, "VALIDATION_FAILED", "Mot de passe de 12 caractères minimum")
    if not set(body.get("roles", [])) <= ROLES:
        raise ApiError(422, "VALIDATION_FAILED", "Rôle inconnu")
    # La logistique ne crée que des comptes livreurs (rôle courier seul), jamais d'autres rôles
    if "admin" not in admin.roles and body.get("roles") != ["courier"]:
        raise ApiError(403, "FORBIDDEN", "La logistique ne peut créer que des comptes livreurs")
    if not body.get("email") or not body.get("display_name"):
        raise ApiError(422, "VALIDATION_FAILED", "E-mail et nom obligatoires")
    try:
        uid = await store.create_user(body["email"].lower(), body["display_name"], hash_secret(body["password"]), body["roles"], admin.sub)
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "EMAIL_TAKEN", "Un compte existe déjà avec cet e-mail") from None
    log(logger, logging.INFO, "admin_user_created", category="audit", user_sub=admin.sub, target=str(uid), roles=body["roles"])
    return {"user_id": str(uid)}


async def set_role(store, body: dict, admin: Principal) -> dict:
    if body.get("role") not in ROLES or body.get("action") not in ("grant", "revoke"):
        raise ApiError(422, "VALIDATION_FAILED", "Rôle ou action invalide")
    if body["user_id"] == admin.sub and body["role"] == "admin" and body["action"] == "revoke":
        raise ApiError(409, "SELF_LOCKOUT", "Un administrateur ne peut pas retirer son propre rôle admin")
    await store.set_role(body["user_id"], body["role"], body["action"] == "grant", admin.sub)
    log(logger, logging.INFO, "admin_role_changed", category="audit", user_sub=admin.sub, target=body["user_id"],
        role=body["role"], action=body["action"])
    return {"user_id": body["user_id"], "roles": await store.roles(body["user_id"])}


async def update_user(store, user_id: str, body: dict, admin: Principal) -> dict:
    active, name = body.get("is_active"), body.get("display_name")
    if active is None and not name:
        raise ApiError(422, "VALIDATION_FAILED", "Rien à modifier (is_active ou display_name)")
    if user_id == admin.sub and active is False:
        raise ApiError(409, "SELF_LOCKOUT", "Un administrateur ne peut pas désactiver son propre compte")
    if not await store.update_user(user_id, active, name):
        raise ApiError(404, "NOT_FOUND", "Utilisateur introuvable")
    log(logger, logging.INFO, "admin_user_updated", category="audit", user_sub=admin.sub, target=user_id, is_active=active, display_name=name)
    return {"user_id": user_id, "is_active": active, "display_name": name}


async def delete_user(store, user_id: str, admin: Principal) -> None:
    if user_id == admin.sub:
        raise ApiError(409, "SELF_LOCKOUT", "Un administrateur ne peut pas supprimer son propre compte")
    user = await store.get_user(user_id)
    if not user or not await store.delete_user(user_id):
        raise ApiError(404, "NOT_FOUND", "Utilisateur introuvable")
    log(logger, logging.INFO, "admin_user_deleted", category="audit", user_sub=admin.sub, target=user_id, email=user["email"])


async def reset_password(store, user_id: str, body: dict, admin: Principal) -> None:
    if len(str(body.get("password", ""))) < 12:
        raise ApiError(422, "VALIDATION_FAILED", "Mot de passe de 12 caractères minimum")
    if not await store.set_password(user_id, hash_secret(body["password"])):
        raise ApiError(404, "NOT_FOUND", "Utilisateur introuvable")
    log(logger, logging.INFO, "admin_password_reset", category="audit", user_sub=admin.sub, target=user_id)
