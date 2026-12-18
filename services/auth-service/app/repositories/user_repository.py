"""Accès au schéma auth (rôle PostgreSQL svc_auth).

Seul module du service qui écrit du SQL. Les tables (data/databases/postgres/sql/04_auth.sql) sont nommées sans préfixe :
le search_path du rôle svc_auth vaut « auth ». Tables : users, roles, user_roles, service_clients, refresh_tokens,
access_denials.
Entrées : pool asyncpg créé par main.py (lifespan), appelé par services/ ; identifiants (uuid sous forme de texte), empreintes bcrypt / SHA-256.
Sorties : dictionnaires prêts à renvoyer en JSON (les uuid sont convertis en texte).
Règles : refresh token consommé une seule fois (UPDATE ... RETURNING) ; désactiver un compte ou changer son mot de passe
révoque ses refresh tokens ; supprimer un compte efface granted_by chez les autres (rôles et sessions en cascade).
"""
import asyncpg


class UserStore:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def find_active_by_email(self, email: str):
        row = await self.pool.fetchrow("SELECT user_id, password_hash FROM users WHERE email = $1 AND is_active", email)
        return None if row is None else {**dict(row), "roles": await self.roles(row["user_id"])}

    async def roles(self, user_id) -> list[str]:
        rows = await self.pool.fetch("SELECT r.name FROM user_roles ur JOIN roles r USING (role_id) WHERE ur.user_id = $1::uuid ORDER BY r.name", str(user_id))
        return [r["name"] for r in rows]

    async def find_service_client(self, client_id: str):
        return await self.pool.fetchrow("SELECT api_key_hash, allowed_scopes FROM service_clients WHERE client_id = $1 AND is_active", client_id)

    async def store_refresh(self, user_id, token_hash: str, ttl_seconds: int) -> None:
        await self.pool.execute("INSERT INTO refresh_tokens (user_id, token_hash, expires_at) VALUES ($1::uuid, $2, now() + make_interval(secs => $3))",
                                str(user_id), token_hash, ttl_seconds)

    async def consume_refresh(self, token_hash: str):
        """Usage unique : le refresh token est révoqué au moment où il est consommé."""
        return await self.pool.fetchval("UPDATE refresh_tokens SET revoked_at = now() WHERE token_hash = $1 AND revoked_at IS NULL "
                                        "AND expires_at > now() RETURNING user_id", token_hash)

    async def touch_login(self, user_id) -> None:
        await self.pool.execute("UPDATE users SET last_login_at = now() WHERE user_id = $1", user_id)

    async def create_user(self, email: str, name: str, password_hash: str, roles: list[str], granted_by: str):
        async with self.pool.acquire() as conn, conn.transaction():
            uid = await conn.fetchval("INSERT INTO users (email, display_name, password_hash) VALUES ($1, $2, $3) RETURNING user_id",
                                      email, name, password_hash)
            await conn.execute("INSERT INTO user_roles (user_id, role_id, granted_by) SELECT $1, role_id, $2::uuid FROM roles WHERE name = ANY($3::text[])",
                               uid, _uuid_or_none(granted_by), roles)
            return uid

    async def set_role(self, user_id: str, role: str, grant: bool, by: str) -> None:
        if grant:
            await self.pool.execute("INSERT INTO user_roles (user_id, role_id, granted_by) SELECT $1::uuid, role_id, $3::uuid FROM roles WHERE name = $2 "
                                    "ON CONFLICT DO NOTHING", user_id, role, _uuid_or_none(by))
        else:
            await self.pool.execute("DELETE FROM user_roles WHERE user_id = $1::uuid AND role_id = (SELECT role_id FROM roles WHERE name = $2)", user_id, role)

    # --- Administration (écran « Comptes & accès ») ---

    async def list_users(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT u.user_id, u.email, u.display_name, u.is_active, u.created_at, u.last_login_at, "
            "COALESCE(array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL), '{}') AS roles, "
            "MAX(ur.granted_at) AS roles_changed_at "
            "FROM users u LEFT JOIN user_roles ur USING (user_id) LEFT JOIN roles r USING (role_id) "
            "GROUP BY u.user_id ORDER BY u.is_active DESC, u.display_name")
        return [{**dict(r), "user_id": str(r["user_id"]), "roles": list(r["roles"])} for r in rows]

    async def update_user(self, user_id: str, is_active: bool | None, display_name: str | None) -> bool:
        async with self.pool.acquire() as conn, conn.transaction():
            found = await conn.fetchval(
                "UPDATE users SET is_active = COALESCE($2, is_active), display_name = COALESCE($3, display_name) "
                "WHERE user_id = $1::uuid RETURNING true", user_id, is_active, display_name)
            if found and is_active is False:   # un compte désactivé perd aussi ses sessions en cours
                await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1::uuid AND revoked_at IS NULL", user_id)
            return bool(found)

    async def set_password(self, user_id: str, password_hash: str) -> bool:
        async with self.pool.acquire() as conn, conn.transaction():
            found = await conn.fetchval("UPDATE users SET password_hash = $2 WHERE user_id = $1::uuid RETURNING true", user_id, password_hash)
            await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1::uuid AND revoked_at IS NULL", user_id)
            return bool(found)

    async def get_user(self, user_id: str) -> dict | None:
        row = await self.pool.fetchrow("SELECT user_id, email, display_name, is_active, created_at, last_login_at FROM users WHERE user_id = $1::uuid", user_id)
        return None if row is None else {**dict(row), "user_id": str(row["user_id"])}

    async def delete_user(self, user_id: str) -> bool:
        """Suppression définitive. Les rôles et sessions partent en cascade ; « attribué par » est effacé
        chez les autres comptes (l'historique reste dans le journal d'audit)."""
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("UPDATE user_roles SET granted_by = NULL WHERE granted_by = $1::uuid", user_id)
            return bool(await conn.fetchval("DELETE FROM users WHERE user_id = $1::uuid RETURNING true", user_id))

    async def list_roles(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT r.name, r.description, COUNT(u.user_id) FILTER (WHERE u.is_active) AS active_members "
            "FROM roles r LEFT JOIN user_roles ur USING (role_id) LEFT JOIN users u USING (user_id) GROUP BY r.role_id ORDER BY r.role_id")
        return [dict(r) for r in rows]

    async def list_clients(self) -> list[dict]:
        rows = await self.pool.fetch("SELECT client_id, allowed_scopes, is_active, created_at FROM service_clients ORDER BY client_id")
        return [{**dict(r), "allowed_scopes": list(r["allowed_scopes"])} for r in rows]

    async def list_denials(self, limit: int) -> list[dict]:
        rows = await self.pool.fetch("SELECT * FROM access_denials ORDER BY occurred_at DESC LIMIT $1", limit)
        return [dict(r) for r in rows]

    async def log_denial(self, sub, code: int, method: str, path: str, reason: str) -> None:
        await self.pool.execute("INSERT INTO access_denials (user_sub, http_code, method, path, reason) VALUES ($1, $2, $3, $4, $5)",
                                sub, code, method, path, reason)


def _uuid_or_none(v: str | None):
    return v if v and len(v) == 36 else None
