"""Accès à la table orders.customers.

Entrées : le pool asyncpg (services/order_service.py), e-mail et identité du client.
Sorties : customer_id créé ; ligne client (customer_id, email, first_name, last_name, country_code, created_at) ou None.
Erreurs : asyncpg.UniqueViolationError si l'e-mail existe déjà (traduite en 409 EMAIL_TAKEN par le service).
"""
from uuid import UUID


async def insert_customer(pool, email: str, first_name: str, last_name: str, phone: str | None, country_code: str | None) -> UUID:
    return await pool.fetchval(
        "INSERT INTO customers (email, first_name, last_name, phone, country_code) VALUES ($1,$2,$3,$4,COALESCE($5,'FR')) RETURNING customer_id",
        email, first_name, last_name, phone, country_code)


async def find_by_email(pool, email: str):
    return await pool.fetchrow(
        "SELECT customer_id, email, first_name, last_name, country_code, created_at FROM customers WHERE email = $1", email)
