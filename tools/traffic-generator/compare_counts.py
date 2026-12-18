"""Preuve d'exactly-once (ADR-009) : après un arrêt brutal du driver Spark Streaming, on compare
le nombre de paiements encaissés dans Kafka et la somme calculée par Spark (kpi_realtime) dans PostgreSQL. Écart attendu : 0.

Lancé par : make check-counts (conteneur traffic-generator, profils stream et demo), après l'arrêt brutal
(tools/chaos/kill_spark_streaming.sh).
Entrées : topic watchstore.payments.v1 lu de bout en bout (KAFKA_BOOTSTRAP, kafka:9092 par défaut, read_committed, groupe jetable count-<pid>,
offsets non validés) ; table analytics.kpi_windows (metric = 'orders_count') via ANALYTICS_DSN (rôle backup_ro).
Sortie : trois lignes sur la sortie standard (Kafka, Spark, écart). Aucune écriture.
Limite : un paiement est compté au micro-lot suivant (10 s au plus) ; un paiement arrivé plus de 10 min après son heure
métier (au-delà du watermark de kpi_realtime) n'est jamais compté. Attendre ~10 s sans trafic avant de comparer.
"""
import asyncio
import json
import os

import asyncpg
from confluent_kafka import Consumer, TopicPartition

KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")


def kafka_count() -> int:
    c = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": f"count-{os.getpid()}", "auto.offset.reset": "earliest",
                  "enable.auto.commit": False, "isolation.level": "read_committed"})
    meta = c.list_topics("watchstore.payments.v1").topics["watchstore.payments.v1"]
    parts = [TopicPartition("watchstore.payments.v1", p, 0) for p in meta.partitions]
    c.assign(parts)
    ends = {p.partition: c.get_watermark_offsets(p)[1] for p in parts}
    done, n = set(), 0
    while len(done) < len(parts):
        m = c.poll(2.0)
        if m is None:
            break
        if not m.error() and json.loads(m.value())["event_type"] == "payment_captured":
            n += 1
        if m.offset() + 1 >= ends[m.partition()]:
            done.add(m.partition())
    c.close()
    return n


async def spark_count() -> int:
    conn = await asyncpg.connect(os.environ["ANALYTICS_DSN"])
    v = await conn.fetchval("SELECT COALESCE(SUM(value), 0)::bigint FROM analytics.kpi_windows WHERE metric = 'orders_count'")
    await conn.close()
    return v


if __name__ == "__main__":
    k, f = kafka_count(), asyncio.run(spark_count())
    print(f"Kafka (payment_captured) : {k}\nSpark (orders_count)      : {f}\nÉcart                     : {k - f}")
