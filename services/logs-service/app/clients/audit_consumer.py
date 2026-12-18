"""Consomme watchstore.audit.v1 (alimenté par Fluent Bit) et fait écrire le journal d'audit chaîné.

Un seul consommateur et une seule partition : l'ordre de la chaîne est garanti.
Offset validé APRÈS l'insertion, insertion idempotente (source_key unique) : rien n'est perdu ni doublé.

Entrée : messages JSON du topic watchstore.audit.v1 (Fluent Bit, lignes de log category=audit), groupe logs-audit,
isolation read_committed, lecture depuis le début si aucun offset n'est validé.
Sortie : une ligne par message dans audit.events, écrite par services/audit_service.append() (prev_hash, hash, chemin masqué).
Kafka absent (profil stream arrêté) : log audit_consumer_retry, nouvel essai 10 s plus tard ; le service HTTP reste disponible.
Lancé en tâche de fond par le lifespan de main.py (run).
"""
import asyncio
import logging

from aiokafka import AIOKafkaConsumer
from watchstore_common.logs import log

from ..services.audit_service import append

logger = logging.getLogger("logs.audit")


async def run(pool, bootstrap: str, topic: str) -> None:
    while True:   # le service démarre même si Kafka n'est pas lancé (profil core) : on réessaie
        consumer = AIOKafkaConsumer(topic, bootstrap_servers=bootstrap, group_id="logs-audit", enable_auto_commit=False,
                                    auto_offset_reset="earliest", isolation_level="read_committed")
        try:
            await consumer.start()
            log(logger, logging.INFO, "audit_consumer_started", topic=topic)
            async for msg in consumer:
                async with pool.acquire() as conn:
                    await append(conn, msg.value)
                await consumer.commit()
        except Exception as e:  # noqa: BLE001
            log(logger, logging.WARNING, "audit_consumer_retry", error=str(e))
            await asyncio.sleep(10)
        finally:
            await consumer.stop()
