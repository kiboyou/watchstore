"""Accès au schéma payments : table payments et outbox (data/databases/postgres/sql/).

Entrées : une connexion ou le pool asyncpg (fournis par services/payment_service.py), Idempotency-Key, identifiants.
Sorties : lignes limitées à PAYMENT_COLS (contrat, schéma Payment : ni idem_key, ni card_last4, ni empreinte) ;
  événement outbox payment_captured / payment_refused publié par Debezium dans watchstore.payments.v1.
Règles : un seul paiement par Idempotency-Key (INSERT ... ON CONFLICT (idem_key) DO NOTHING : None si la clé est déjà prise).
"""
from uuid import UUID

from watchstore_common.events import write_outbox

# Colonnes exposées (contrat, schéma Payment) : ni idem_key, ni card_last4, ni empreinte
PAYMENT_COLS = "payment_id, order_id, amount_cents, currency, method, status, refusal_reason, provider, created_at"


async def find_by_key(conn, idem_key: str):
    return await conn.fetchrow(f"SELECT {PAYMENT_COLS} FROM payments WHERE idem_key = $1", idem_key)


async def insert_payment(conn, *, order_id, idem_key: str, amount_cents: int, method: str, status: str, reason: str | None,
                         card_last4: str | None, customer_id, fingerprint: str | None, provider: str, provider_ref: str | None):
    """Renvoie (payment_id, created_at), ou None si une requête concurrente a déjà enregistré la même clé."""
    return await conn.fetchrow(
        "INSERT INTO payments (order_id, idem_key, amount_cents, method, status, refusal_reason, card_last4, "
        "customer_id, card_fingerprint, provider, provider_ref) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) "
        "ON CONFLICT (idem_key) DO NOTHING RETURNING payment_id, created_at",
        order_id, idem_key, amount_cents, method, status, reason, card_last4, customer_id, fingerprint, provider, provider_ref)


async def write_event(conn, order_id, event_type: str, payload: dict) -> None:
    await write_outbox(conn, order_id, event_type, "payments-service", payload)


async def by_order(pool, order_id: UUID):
    return await pool.fetch(f"SELECT {PAYMENT_COLS} FROM payments WHERE order_id = $1 ORDER BY created_at", order_id)


async def by_id(pool, payment_id: UUID):
    return await pool.fetchrow(f"SELECT {PAYMENT_COLS} FROM payments WHERE payment_id = $1", payment_id)
