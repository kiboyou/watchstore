"""Enveloppe commune des événements (contracts/events/event_envelope.schema.json).

La colonne outbox.payload contient l'enveloppe COMPLÈTE : Debezium la publie telle quelle,
donc les jobs PySpark (streaming et lake) lisent le même format quel que soit le producteur.

envelope() : {event_id (uuid4), event_type, event_time (heure UTC ISO 8601, temps métier des fenêtres Spark), source,
schema_version=1, trace_id, payload}. write_outbox(conn, ...) : INSERT dans la table outbox du schéma courant (search_path
du rôle svc_<nom>), à appeler DANS la transaction métier (pattern outbox, ADR-018). aggregate_id devient la clé du
message Kafka ; aggregate_type choisit le topic watchstore.<aggregate_type>.v1 (connecteur Debezium EventRouter).
Utilisé par orders, inventory et payments.
"""
import json
import uuid
from datetime import datetime, timezone

from .errors import current_trace_id


def envelope(event_type: str, source: str, payload: dict) -> tuple[uuid.UUID, str]:
    event_id = uuid.uuid4()
    doc = {"event_id": str(event_id), "event_type": event_type, "event_time": datetime.now(timezone.utc).isoformat(),
           "source": source, "schema_version": 1, "trace_id": current_trace_id(), "payload": payload}
    return event_id, json.dumps(doc, default=str)


async def write_outbox(conn, aggregate_id, event_type: str, source: str, payload: dict, *, aggregate_type: str | None = None) -> None:
    """aggregate_type choisit le topic (Debezium : watchstore.<aggregate_type>.v1) ; absent = valeur par défaut de la table."""
    event_id, doc = envelope(event_type, source, payload)
    if aggregate_type is None:
        await conn.execute("INSERT INTO outbox (event_id, aggregate_id, event_type, payload) VALUES ($1, $2, $3, $4::jsonb)",
                           event_id, aggregate_id, event_type, doc)
    else:
        await conn.execute("INSERT INTO outbox (event_id, aggregate_type, aggregate_id, event_type, payload) VALUES ($1, $2, $3, $4, $5::jsonb)",
                           event_id, aggregate_type, aggregate_id, event_type, doc)
