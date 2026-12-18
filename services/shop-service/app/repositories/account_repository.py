"""Accès aux tables shop.accounts et shop.sessions (rôle svc_shop, data/databases/postgres/sql/11_shop.sql).

Entrées : pool asyncpg (app.state.pool, créé par le lifespan de main.py), e-mail en minuscules, empreintes scrypt et SHA-256.
Sorties : lignes asyncpg.Record ou None. insert_account() laisse remonter asyncpg.UniqueViolationError (e-mail déjà pris) :
le service la traduit en 409 EMAIL_TAKEN. Une session n'est valable que si expires_at est dans le futur.
"""
from datetime import datetime
from uuid import UUID

import asyncpg


async def insert_account(pool, email: str, password_hash: str, first_name: str, last_name: str) -> asyncpg.Record:
    return await pool.fetchrow(
        "INSERT INTO accounts (email, password_hash, first_name, last_name) VALUES ($1,$2,$3,$4) "
        "RETURNING account_id, email, first_name, last_name, created_at",
        email, password_hash, first_name, last_name)


async def find_by_email(pool, email: str) -> asyncpg.Record | None:
    return await pool.fetchrow("SELECT * FROM accounts WHERE email = $1", email)


async def insert_session(pool, token_hash: str, account_id: UUID, expires: datetime) -> None:
    await pool.execute("INSERT INTO sessions (token_hash, account_id, expires_at) VALUES ($1,$2,$3)", token_hash, account_id, expires)


async def delete_session(pool, token_hash: str) -> None:
    await pool.execute("DELETE FROM sessions WHERE token_hash = $1", token_hash)


async def find_by_session(pool, token_hash: str) -> asyncpg.Record | None:
    return await pool.fetchrow(
        "SELECT a.account_id, a.email, a.first_name, a.last_name, a.created_at FROM sessions s JOIN accounts a USING (account_id) "
        "WHERE s.token_hash = $1 AND s.expires_at > now()", token_hash)
