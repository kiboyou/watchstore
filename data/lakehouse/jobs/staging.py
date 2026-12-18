"""raw > staging : typage, dédoublonnage sur event_id, pseudonymisation de l'identifiant client, quarantaine.

Usage : spark-submit jobs/staging.py <orders|inventory|payments|shipments> [--date YYYY-MM-DD]
Idempotent : on réécrit la partition de la date traitée (replaceWhere), relancer ne crée pas de doublon.
Topic encore vide (table raw absente, ex. shipments avant le premier envoi) : on traite un jeu vide,
ce qui crée quand même les tables staging et quarantine (le job curated peut les lire).

Entrée : raw/kafka/watchstore.<entité>.v1, partition ingest_date = --date (journée de la veille via le cron Ofelia).
Traitement : décodage de l'enveloppe (from_json), dédoublonnage sur event_id, extraction des champs du payload
propres à l'entité, customer_id remplacé par customer_key (HMAC-SHA256 avec PII_HASH_SECRET), règles de qualité
du jeu DATASETS[entité] (conf/quality_rules.yaml, via quality.split).
Sorties : staging/<entité> (lignes valides) et quarantine/<entité> (rejets + _violations + rejected_at), Delta
partitionné par process_date ; rapport de qualité dans consumption/quality_report (une ligne par mesure) ;
métrique staging-<entité> {read, valid, rejected, warned} vers la Pushgateway.
"""
import argparse
import hashlib
import hmac
import os
from datetime import date

from common import ZONES, push_success, spark
from delta.tables import DeltaTable
from pyspark.sql import functions as F
from pyspark.sql.types import StringType
from quality import save_report, split

ENVELOPE = ("event_id STRING, event_type STRING, event_time TIMESTAMP, source STRING, "
            "schema_version INT, trace_id STRING, payload STRING")
# Schéma écrit par raw_ingest.py : sert à fabriquer un jeu vide quand le topic n'a encore rien reçu
RAW_SCHEMA = ("key STRING, value STRING, topic STRING, partition INT, offset LONG, kafka_ts TIMESTAMP, "
              "ingested_at TIMESTAMP, ingest_date DATE")
ORDER_LINES = "array<struct<product_id:string,quantity:int,unit_price_cents:long>>"
SHIPMENT_LINES = "array<struct<product_id:string,quantity:int>>"
DATASETS = {"orders": "staging_orders", "inventory": "fact_stock_snapshots",
            "payments": "staging_payments", "shipments": "staging_shipments"}


def pseudonymize(secret: str):
    """RGPD : l'identifiant client (customer_id) ne dépasse jamais raw. HMAC-SHA256 avec un secret du .env :
    même client => même customer_key (on peut compter les clients distincts), sans pouvoir remonter au client."""
    key = secret.encode()

    def f(v):
        return None if v is None else hmac.new(key, v.strip().lower().encode(), hashlib.sha256).hexdigest()
    return F.udf(f, StringType())


def read_raw(s, entity: str, day: str):
    path = f"{ZONES['raw']}/kafka/watchstore.{entity}.v1"
    if DeltaTable.isDeltaTable(s, path):
        raw = s.read.format("delta").load(path)
    else:
        print(f"{path} absent (aucun message reçu sur ce topic) : traitement d'un jeu vide")
        raw = s.createDataFrame([], RAW_SCHEMA)
    return raw.where(F.col("ingest_date") == day)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("entity", choices=sorted(DATASETS))
    ap.add_argument("--date", default=date.today().isoformat())
    a = ap.parse_args()
    s = spark(f"staging-{a.entity}")

    raw = (read_raw(s, a.entity, a.date)
           .select(F.from_json("value", ENVELOPE).alias("e"), "offset", "partition").select("e.*", "offset", "partition"))
    events = raw.dropDuplicates(["event_id"])          # exactly-once côté lake : un event_id = une ligne
    p = "payload"
    field = lambda name: F.get_json_object(p, f"$.{name}")  # noqa: E731

    if a.entity == "orders":
        # Les événements de commande portent customer_id (order_created), jamais l'email.
        # Les changements de statut n'ont pas de customer_id : customer_key nul (règle non bloquante).
        df = events.select(
            "event_id", "event_type", "event_time",
            field("order_id").alias("order_id"),
            field("customer_id").alias("customer_id"),
            field("total_cents").cast("long").alias("total_cents"),
            field("status").alias("status"),
            F.from_json(field("lines"), ORDER_LINES).alias("lines"))       # order_created uniquement
        df = df.withColumn("customer_key", pseudonymize(os.environ["PII_HASH_SECRET"])("customer_id")).drop("customer_id")
    elif a.entity == "inventory":
        df = events.select("event_id", "event_type", F.col("event_time").alias("snapshot_time"),
                           *[field(c).alias(c) for c in ("product_id", "warehouse_id")],
                           *[field(c).cast("int").alias(c) for c in ("on_hand", "reserved", "available", "capacity_units")])
    elif a.entity == "payments":
        df = events.select("event_id", "event_type", "event_time",
                           field("order_id").alias("order_id"),
                           field("amount_cents").cast("long").alias("amount_cents"),
                           field("reason").alias("refusal_reason"))
    else:
        # shipment_created : émis par le service Commandes au passage d'une commande à « shipped »
        df = events.select("event_id", "event_type", F.col("event_time").alias("shipped_at"),
                           field("order_id").alias("order_id"),
                           field("order_ref").alias("order_ref"),
                           field("customer_id").alias("customer_id"),
                           field("destination_country").alias("destination_country"),
                           F.from_json(field("lines"), SHIPMENT_LINES).alias("lines"))
        df = df.withColumn("customer_key", pseudonymize(os.environ["PII_HASH_SECRET"])("customer_id")).drop("customer_id")

    valid, rejected, report = split(df.withColumn("process_date", F.lit(a.date).cast("date")), DATASETS[a.entity])
    for target, frame in ((f"{ZONES['staging']}/{a.entity}", valid), (f"{ZONES['quarantine']}/{a.entity}", rejected)):
        (frame.write.format("delta").mode("overwrite").option("replaceWhere", f"process_date = '{a.date}'")
         .option("mergeSchema", "true")               # nouvelles colonnes (lines, customer_key...) sur une table existante
         .partitionBy("process_date").save(target))
    # Détail par règle : nombre de lignes rejetées portant chaque violation (une ligne peut en porter plusieurs)
    per_rule = {f"regle:{r['v']}": r["n"] for r in
                rejected.select(F.explode("_violations").alias("v")).groupBy("v").agg(F.count("*").alias("n")).collect()}
    save_report(s, f"{ZONES['consumption']}/quality_report", DATASETS[a.entity], a.entity, a.date, {**report, **per_rule})
    push_success(f"staging-{a.entity}", report)
    print(f"staging {a.entity} {a.date} : {report}")


if __name__ == "__main__":
    main()
