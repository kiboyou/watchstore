"""Dead letter queue : un message illisible ne fait jamais tomber un job ; il part dans <topic>.dlq avec la raison.

Une requête par topic lu (payments, inventory, clickstream), et non une par job : chaque message
rejeté n'est écrit qu'une fois. Format : {"reason": "...", "raw": "<message d'origine>"}. Aucun consommateur
(inspection manuelle). Sink Kafka de Spark : au moins une fois (un rejeu peut republier un message déjà rejeté).
"""
from __future__ import annotations

from .common import checkpoint_root, dead_letters, env

TOPICS = ("watchstore.payments.v1", "watchstore.inventory.v1", "watchstore.clickstream.v1")


def start(raw_by_topic: dict):
    queries = []
    for topic, raw in raw_by_topic.items():
        name = "dlq_" + topic.split(".")[1]
        queries.append(dead_letters(raw).writeStream.queryName(name).format("kafka")
                       .option("kafka.bootstrap.servers", env("KAFKA_BOOTSTRAP", "kafka:9092"))
                       .option("topic", f"{topic}.dlq")
                       .option("checkpointLocation", f"{checkpoint_root()}/{name}")
                       .trigger(processingTime="60 seconds").start())
    return queries
