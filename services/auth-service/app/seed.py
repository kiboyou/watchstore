"""Données de démonstration du service Auth (make seed). Idempotent.
Mots de passe et clés lus dans l'environnement (.env), jamais dans le dépôt. Stockés hachés (bcrypt).

Lancé par le conteneur seed-auth (tools/compose.yaml, « python -m app.seed ») une fois Auth en bonne santé.
Entrées : DATABASE_URL, DEMO_PASSWORD, SVC_ORDERS_API_KEY, SVC_CATALOG_API_KEY, SVC_WEB_API_KEY.
Sorties : un compte <rôle>@watchstore.local par rôle humain (admin, catalog_manager, analyst, logistics), créé s'il
n'existe pas (mot de passe existant conservé) ; comptes techniques svc-orders, svc-catalog, svc-web dont la clé et les
scopes sont réécrits à chaque passage (tables auth.users, auth.user_roles, auth.service_clients).
svc-web sert à la boutique (services/shop-service) et au générateur de trafic : orders:create (clients, commandes) et
fraud:read (état de fraude d'un client lu au Dashboard avant le paiement)."""
import asyncio
import os

import asyncpg

from .security.passwords import hash_secret

SERVICE_CLIENTS = {   # scopes : docs/security/rbac_matrix.md
    "svc-orders": ("SVC_ORDERS_API_KEY", ["catalog:read", "inventory:reserve", "payments:charge"]),
    "svc-catalog": ("SVC_CATALOG_API_KEY", ["inventory:init", "orders:exists"]),
    "svc-web": ("SVC_WEB_API_KEY", ["orders:create", "fraud:read"]),   # site marchand (boutique) et générateur de trafic
}


async def main() -> None:
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    demo = os.environ["DEMO_PASSWORD"]
    for role in ("admin", "catalog_manager", "analyst", "logistics"):
        email = f"{role}@watchstore.local"
        await conn.execute("INSERT INTO users (email, display_name, password_hash) VALUES ($1, $2, $3) ON CONFLICT (email) DO NOTHING",
                           email, role.replace("_", " ").title(), hash_secret(demo))
        await conn.execute("INSERT INTO user_roles (user_id, role_id) SELECT u.user_id, r.role_id FROM users u, roles r "
                           "WHERE u.email = $1 AND r.name = $2 ON CONFLICT DO NOTHING", email, role)
        print(f"utilisateur {email} ({role})")
    for client_id, (env, scopes) in SERVICE_CLIENTS.items():
        await conn.execute("INSERT INTO service_clients (client_id, api_key_hash, allowed_scopes) VALUES ($1, $2, $3) "
                           "ON CONFLICT (client_id) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash, allowed_scopes = EXCLUDED.allowed_scopes",
                           client_id, hash_secret(os.environ[env]), scopes)
        print(f"compte technique {client_id}")
    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
