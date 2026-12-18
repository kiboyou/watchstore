"""Accès à la table audit.events (rôle PostgreSQL svc_logs : INSERT et SELECT seulement).

Entrées : pool asyncpg (app.state.pool) ou connexion (consommateur Kafka), filtres de lecture, entrée d'audit chaînée.
Sorties : lignes asyncpg ; insert_chained() renvoie l'id inséré ou None si source_key existe déjà (message relu).
Mécanisme : verrou consultatif pg_advisory_xact_lock pris dans la transaction (écrivain unique de la chaîne).
LOCK TABLE ... SHARE ROW EXCLUSIVE exigerait UPDATE, DELETE ou TRUNCATE, retirés à svc_logs (table en ajout seul).
occurred_at arrive en texte ISO 8601 (gardé tel quel pour le hachage) : $2::text::timestamptz le convertit côté PostgreSQL.
"""
import json
from collections.abc import Callable


async def list_events(pool, action: str | None, user_sub: str | None, limit: int) -> list:
    return await pool.fetch(
        "SELECT id, occurred_at, service, language, action, user_sub, http_code, method, path, reason, trace_id FROM audit.events "
        "WHERE ($1::text IS NULL OR action = $1) AND ($2::text IS NULL OR user_sub = $2) ORDER BY id DESC LIMIT $3",
        action, user_sub, limit)


async def all_events(pool) -> list:
    return await pool.fetch(
        "SELECT id, occurred_at, service, language, action, user_sub, http_code, method, path, reason, trace_id, details, prev_hash, hash "
        "FROM audit.events ORDER BY id")


async def insert_chained(conn, key: str, entry: dict, genesis: str, hash_of: Callable[[str, dict], str]):
    """Insère l'entrée à la suite de la dernière, dans une transaction qui verrouille la table (un seul écrivain)."""
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('audit.events'))")   # un seul écrivain de la chaîne
        prev = await conn.fetchval("SELECT hash FROM audit.events ORDER BY id DESC LIMIT 1") or genesis
        return await conn.fetchval(
            "INSERT INTO audit.events (source_key, occurred_at, service, language, action, user_sub, http_code, method, path, reason, trace_id, details, prev_hash, hash) "
            "VALUES ($1, $2::text::timestamptz, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::jsonb, $13, $14) ON CONFLICT (source_key) DO NOTHING RETURNING id",
            key, entry["occurred_at"], entry["service"], entry["language"], entry["action"], entry["user_sub"],
            entry["http_code"], entry["method"], entry["path"], entry["reason"], entry["trace_id"],
            json.dumps(entry["details"]) if entry["details"] else None, prev, hash_of(prev, entry))
