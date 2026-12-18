"""Outils communs des tests : Spark local, événements fabriqués, double du contexte d'écriture (aucun Kafka ni PostgreSQL).

event(...) fabrique un message Kafka brut (enveloppe JSON) ; raw_df(...) en fait un DataFrame à colonne « value » ;
FakeContext garde en mémoire les KPI, mesures et alertes écrites, et range l'état des règles dans un dossier temporaire ;
Stream rejoue un flux par fichiers : chaque add() dépose un fichier puis relance la requête depuis son checkpoint.
"""
import json
import os
import uuid
from datetime import datetime, timezone

import pytest

pyspark = pytest.importorskip("pyspark")
from jobs.common import StateFiles  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402

MINUTE = 60_000


@pytest.fixture(scope="session")
def spark():
    s = (SparkSession.builder.master("local[1]").appName("test-streaming")
         .config("spark.sql.shuffle.partitions", "1").config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.enabled", "false").getOrCreate())
    s.sparkContext.setLogLevel("ERROR")
    return s


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def event(event_type: str, at_ms: int, event_id: str = None, **payload) -> str:
    return json.dumps({"event_id": event_id or str(uuid.uuid4()), "event_type": event_type, "event_time": iso(at_ms),
                       "source": "test", "schema_version": 1, "payload": payload})


def raw_df(spark, messages):
    return spark.createDataFrame([(m,) for m in messages], "value string")


class FakeContext:
    def __init__(self, spark, tmp):
        self.spark, self.tmp = spark, str(tmp)
        self.kpis, self.fills, self.alerts = [], [], []
        self.pg = self

    def upsert_kpis(self, rows, batch_id):
        self.kpis.append(list(rows))

    def upsert_fills(self, rows):
        self.fills.extend(rows)

    def emit_alerts(self, alerts):
        self.alerts.extend(alerts)

    def state(self, query):
        return StateFiles(self.spark, f"{self.tmp}/{query}/state")


class Stream:
    """Flux de fichiers texte (une ligne = un message) ; run() traite ce qui est disponible depuis le checkpoint."""

    def __init__(self, spark, tmp, query, ctx):
        self.spark, self.query, self.ctx, self.n = spark, query, ctx, 0
        self.src, self.cp = os.path.join(str(tmp), "in"), os.path.join(str(tmp), "cp")
        os.makedirs(self.src, exist_ok=True)

    def add(self, *messages):
        self.n += 1
        tmp = os.path.join(self.src, f".{self.n}.tmp")
        with open(tmp, "w") as f:
            f.write("\n".join(messages) + "\n")
        os.rename(tmp, os.path.join(self.src, f"{self.n:04d}.txt"))   # dépôt atomique : le fichier est lu entier
        raw = self.spark.readStream.schema("value string").text(self.src)
        q = self.query.start(self.ctx, raw, checkpoint=self.cp, available_now=True)
        q.awaitTermination()
        if q.exception():
            raise q.exception()
