"""Journal d'audit chaîné : écriture depuis Kafka, lecture filtrée et vérification de toute la chaîne.

Entrées : message Kafka brut (append), pool asyncpg et filtres action / user_sub / limit (list_entries, verify_chain).
Sorties : append() > True si une ligne a été insérée ; list_entries() > entrées (500 au plus) ; verify_chain() >
{valid, checked, broken_at_id}.
Règles : chemin HTTP masqué (security/masking.py) avant écriture ; empreinte calculée par audit_chain.entry_hash.
"""
import json

from ..repositories import audit_repository
from ..security.masking import mask
from .audit_chain import GENESIS, entry_hash, from_log_record, source_key, verify


async def append(conn, raw: bytes) -> bool:
    rec = json.loads(raw)
    entry = from_log_record(rec)
    if entry["path"]:
        entry["path"] = mask(entry["path"])
    inserted = await audit_repository.insert_chained(conn, source_key(raw), entry, GENESIS, entry_hash)
    return inserted is not None


async def list_entries(pool, action: str | None, user_sub: str | None, limit: int) -> list[dict]:
    rows = await audit_repository.list_events(pool, action, user_sub, min(limit, 500))
    return [dict(r) for r in rows]


async def verify_chain(pool) -> dict:
    rows = await audit_repository.all_events(pool)
    return verify([{**dict(r), "occurred_at": r["occurred_at"].isoformat() if r["occurred_at"] else None,
                    "details": _json(r["details"])} for r in rows])


def _json(v):
    return json.loads(v) if isinstance(v, str) else v
