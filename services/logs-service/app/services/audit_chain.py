"""Journal d'audit infalsifiable : chaque entrée contient l'empreinte de la précédente (chaîne de hachage).

Modifier ou supprimer une ligne casse la chaîne à partir de cette ligne : la vérification le détecte.
En plus, le rôle PostgreSQL du service n'a que INSERT et SELECT (ni UPDATE ni DELETE).

Fonctions pures (aucun accès réseau ni base), utilisées par services/audit_service.py (écriture et vérification) :
- from_log_record() : ligne de log au format commun (contracts/logs/) > entrée d'audit (champs inconnus > details) ;
- canonical() / entry_hash() : hash = SHA-256(prev_hash + JSON canonique des FIELDS), GENESIS = 64 zéros ;
- source_key() : SHA-256 du message Kafka brut (colonne UNIQUE, relecture sans doublon) ;
- verify() : relit la chaîne dans l'ordre des id et renvoie {valid, checked, broken_at_id}.
"""
import hashlib
import json

GENESIS = "0" * 64
FIELDS = ("occurred_at", "service", "language", "action", "user_sub", "http_code", "method", "path", "reason", "trace_id", "details")


def canonical(entry: dict) -> str:
    return json.dumps({k: entry.get(k) for k in FIELDS}, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def entry_hash(prev_hash: str, entry: dict) -> str:
    return hashlib.sha256((prev_hash + canonical(entry)).encode()).hexdigest()


def source_key(raw: bytes) -> str:
    """Identifie un message Kafka : relu après une panne, il n'est pas inséré deux fois."""
    return hashlib.sha256(raw).hexdigest()


def verify(rows: list[dict]) -> dict:
    prev = GENESIS
    for i, r in enumerate(rows):
        if r["prev_hash"] != prev or entry_hash(prev, r) != r["hash"]:
            return {"valid": False, "checked": i, "broken_at_id": r["id"]}
        prev = r["hash"]
    return {"valid": True, "checked": len(rows), "broken_at_id": None}


def from_log_record(rec: dict) -> dict:
    """Transforme une ligne de log (format commun) en entrée d'audit."""
    known = {"ts", "level", "service", "language", "category", "msg", "user_sub", "http_code", "method", "path", "reason", "trace_id",
             "span_id", "logger", "date", "container_id", "container_name", "source", "project"}
    return {
        "occurred_at": rec.get("ts"), "service": rec.get("service"), "language": rec.get("language"),
        "action": rec.get("msg"), "user_sub": rec.get("user_sub"), "http_code": rec.get("http_code"),
        "method": rec.get("method"), "path": rec.get("path"), "reason": rec.get("reason"), "trace_id": rec.get("trace_id"),
        "details": {k: v for k, v in rec.items() if k not in known} or None,
    }
