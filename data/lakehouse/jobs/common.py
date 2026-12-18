"""Session Spark commune : Delta Lake + S3A vers MinIO. Chemins des zones (docs/lake/zones.md).

Fournit à tous les jobs :
- LAKE, ZONES (raw, staging, quarantine, curated, consumption sous s3a://watchstore-lake) et CHECKPOINTS
  (s3a://watchstore-checkpoints/lake, checkpoints Structured Streaming de raw_ingest.py) ;
- spark(app) : SparkSession avec extensions Delta, S3A vers MINIO_ENDPOINT (défaut http://minio:9000) avec
  MINIO_LAKE_KEY / MINIO_LAKE_SECRET, fuseau de session = TZ, SPARK_SHUFFLE_PARTITIONS (défaut 8) ;
- push_success(job, rows) : métriques watchstore_batch_last_success_timestamp_seconds et watchstore_batch_rows
  vers la Pushgateway (PUSHGATEWAY, défaut pushgateway:9091), « au mieux » (avertissement si absente).
"""
from __future__ import annotations  # dict[str, int] | None : l'image Spark a Python 3.8

import logging
import os
import time

from pyspark.sql import SparkSession

LAKE = "s3a://watchstore-lake"
CHECKPOINTS = "s3a://watchstore-checkpoints/lake"
ZONES = {z: f"{LAKE}/{z}" for z in ("raw", "staging", "quarantine", "curated", "consumption")}
# Fuseau des dates métier (ingest_date, process_date, dim_date) : celui du .env (TZ), comme le cron.
# Ainsi « hier » calculé par `date -d yesterday` dans lake-batch désigne la même journée que les partitions.
TIMEZONE = os.environ.get("TZ") or "UTC"
log = logging.getLogger("watchstore.lake")


def spark(app: str) -> SparkSession:
    return (SparkSession.builder.appName(f"watchstore-lake-{app}")
            .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
            .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
            .config("spark.hadoop.fs.s3a.endpoint", os.environ.get("MINIO_ENDPOINT", "http://minio:9000"))
            .config("spark.hadoop.fs.s3a.access.key", os.environ["MINIO_LAKE_KEY"])
            .config("spark.hadoop.fs.s3a.secret.key", os.environ["MINIO_LAKE_SECRET"])
            .config("spark.hadoop.fs.s3a.path.style.access", "true")
            .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
            .config("spark.sql.session.timeZone", TIMEZONE)
            # Volumes de démo (quelques milliers d'événements par jour) : 200 partitions par défaut = lent et gourmand
            .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "8"))
            .config("spark.databricks.delta.optimizeWrite.enabled", "true")
            .getOrCreate())


def push_success(job_name: str, rows: dict[str, int] | None = None) -> None:
    """Métrique de succès des jobs batch (alerte BatchJobNotSucceeded dans prometheus/rules.yml).

    Envoi « au mieux » : appelée APRÈS l'écriture des données. Si la Pushgateway est absente (profil obs
    arrêté), on journalise un avertissement sans faire échouer le job : les données sont déjà écrites.
    """
    gateway = os.environ.get("PUSHGATEWAY", "pushgateway:9091")
    try:
        from prometheus_client import CollectorRegistry, Gauge, push_to_gateway
        reg = CollectorRegistry()
        Gauge("watchstore_batch_last_success_timestamp_seconds", "Dernier succès", ["job_name"], registry=reg).labels(job_name).set(time.time())
        g = Gauge("watchstore_batch_rows", "Lignes traitées", ["job_name", "kind"], registry=reg)
        for kind, n in (rows or {}).items():
            g.labels(job_name, kind).set(n)
        push_to_gateway(gateway, job=f"lake-{job_name}", registry=reg, timeout=5)
    except Exception as e:   # noqa: BLE001 : la métrique ne doit jamais faire échouer un job réussi
        log.warning("job %s réussi mais métrique non envoyée à la Pushgateway (%s) : %s", job_name, gateway, e)
