"""Ingestion CONTINUE Kafka > zone raw (Delta, append-only). Tourne en permanence (conteneur lake-ingest).

On garde le message tel quel + offset, partition et heure d'ingestion : la zone raw est la mémoire longue
au-delà de la rétention Kafka et permet de tout rejouer (ADR-007). Un checkpoint par topic.

Entrées : topics watchstore.<t>.v1 listés dans TOPICS (orders, payments, inventory, shipments, clickstream, catalog,
audit, alerts), lus depuis le début (earliest) en read_committed sur KAFKA_BOOTSTRAP (défaut kafka:9092).
Sortie : une table Delta par topic, s3a://watchstore-lake/raw/kafka/<topic>/, partitionnée par ingest_date
(colonnes key, value, topic, partition, offset, kafka_ts, ingested_at, ingest_date), micro-lot toutes les minutes ;
checkpoints dans s3a://watchstore-checkpoints/lake/raw/<t>. Lancé par le conteneur lake-ingest (run-job.sh).
"""
import os

from common import CHECKPOINTS, ZONES, spark
from pyspark.sql import functions as F

TOPICS = ["orders", "payments", "inventory", "shipments", "clickstream", "catalog", "audit",   # audit : conservation longue
          "alerts"]   # alertes Spark Streaming : lues par personne d'autre, archivées ici
BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP") or "kafka:9092"   # passée au conteneur lake-ingest (lake.yaml)


def main() -> None:
    s = spark("raw-ingest")
    queries = []
    for t in TOPICS:
        topic = f"watchstore.{t}.v1"
        df = (s.readStream.format("kafka")
              .option("kafka.bootstrap.servers", BOOTSTRAP)
              .option("subscribe", topic)
              .option("startingOffsets", "earliest")
              .option("kafka.isolation.level", "read_committed")
              .option("failOnDataLoss", "false")
              .load()
              .select(F.col("key").cast("string").alias("key"), F.col("value").cast("string").alias("value"),
                      "topic", "partition", "offset", F.col("timestamp").alias("kafka_ts"),
                      F.current_timestamp().alias("ingested_at"))
              .withColumn("ingest_date", F.to_date("ingested_at")))
        # Delta + checkpoint = écriture idempotente par micro-batch (exactly-once dans le lake)
        q = (df.writeStream.format("delta").outputMode("append")
             .option("checkpointLocation", f"{CHECKPOINTS}/raw/{t}")
             .partitionBy("ingest_date")
             .trigger(processingTime="1 minute")
             .queryName(f"raw-{t}")
             .start(f"{ZONES['raw']}/kafka/{topic}"))
        queries.append(q)
    s.streams.awaitAnyTermination()


if __name__ == "__main__":
    main()
