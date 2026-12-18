"""Briques communes des jobs PySpark Structured Streaming, garanties de l'ADR-009.

Fournit :
- env(clé, défaut) et les seuils ALERT_* (défauts documentés dans alert_rules.yaml) ;
- spark_session() : une seule SparkSession locale (un seul driver pour les 7 jobs), S3A vers MinIO pour les checkpoints ;
- kafka_stream(spark, topic) : lecture Kafka (read_committed, offsets dans le checkpoint, départ au début du topic) ;
- parse(df) / valid(df) / dead_letters(df) : enveloppe contracts/events/event_envelope.schema.json, messages illisibles
  vers <topic>.dlq ({"reason", "raw"}) ;
- text / num / has : accès au payload JSON ;
- alert(...) : alerte à identifiant déterministe SHA-1 de « type|sujet|déclencheur » : un rejeu donne le même identifiant ;
- Sinks : PostgresSink (upsert JDBC par le driver), publish_alerts (topic watchstore.alerts.v1), StateFiles (état des
  jobs à règles séquentielles, un fichier JSON par micro-lot à côté du checkpoint).
Le code reste compatible Python 3.8 (image spark:3.5.2-python3).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from datetime import datetime, timezone

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

log = logging.getLogger("watchstore.streaming")

ALERTS_TOPIC = "watchstore.alerts.v1"
MINUTE_MS = 60_000


def env(key: str, default: str) -> str:
    """Variable d'environnement ; absente ou vide = défaut."""
    v = os.environ.get(key)
    return default if v is None or not v.strip() else v


class Thresholds:
    """Seuils d'alerte lus à l'appel (les tests peuvent changer l'environnement). Défauts = alert_rules.yaml."""

    @property
    def payment_min_failures(self) -> int: return int(env("ALERT_PAYMENT_MIN_FAILURES", "5"))
    @property
    def payment_min_ratio(self) -> float: return float(env("ALERT_PAYMENT_MIN_RATIO", "0.3"))
    @property
    def order_peak_window_min(self) -> int: return int(env("ALERT_ORDER_PEAK_WINDOW_MIN", "5"))
    @property
    def order_peak_baseline_min(self) -> int: return int(env("ALERT_ORDER_PEAK_BASELINE_MIN", "30"))
    @property
    def order_peak_factor(self) -> float: return float(env("ALERT_ORDER_PEAK_FACTOR", "3"))
    @property
    def order_peak_min_orders(self) -> int: return int(env("ALERT_ORDER_PEAK_MIN_ORDERS", "20"))
    @property
    def cart_min_cents(self) -> int: return int(env("ALERT_CART_MIN_CENTS", "10000"))
    @property
    def warehouse_pct(self) -> float: return float(env("ALERT_WAREHOUSE_PCT", "90"))
    @property
    def fraud_window_min(self) -> int: return int(env("ALERT_FRAUD_WINDOW_MIN", "10"))
    @property
    def fraud_max_refusals(self) -> int: return int(env("ALERT_FRAUD_MAX_REFUSALS", "3"))
    @property
    def fraud_max_cards(self) -> int: return int(env("ALERT_FRAUD_MAX_CARDS", "3"))
    @property
    def fraud_max_attempts(self) -> int: return int(env("ALERT_FRAUD_MAX_ATTEMPTS", "6"))
    @property
    def fraud_amount_ceiling_cents(self) -> int: return int(env("ALERT_FRAUD_AMOUNT_CEILING_CENTS", "400000"))
    @property
    def fraud_amount_factor(self) -> float: return float(env("ALERT_FRAUD_AMOUNT_FACTOR", "5"))


THRESHOLDS = Thresholds()


def checkpoint_root() -> str:
    return env("STREAMING_CHECKPOINTS", "s3a://watchstore-checkpoints/spark-streaming")


def spark_session(app: str = "watchstore-streaming") -> SparkSession:
    """Session unique du processus : mode local, peu de partitions, interface Spark aux historiques bornés (mémoire)."""
    b = (SparkSession.builder.appName(app)
         .master(env("SPARK_MASTER", "local[2]"))
         .config("spark.sql.session.timeZone", "UTC")
         # Quelques événements par seconde : 200 partitions de shuffle = 200 magasins d'état par requête, lent et gourmand
         .config("spark.sql.shuffle.partitions", env("SPARK_SHUFFLE_PARTITIONS", "2"))
         .config("spark.sql.adaptive.enabled", "false")   # sans effet en streaming (avertissement à chaque requête)
         .config("spark.sql.streaming.minBatchesToRetain", "20")
         # Douze requêtes qui tournent toutes les 5 à 10 s : l'interface garderait sinon des milliers de jobs en mémoire
         .config("spark.ui.retainedJobs", "200").config("spark.ui.retainedStages", "200")
         .config("spark.sql.ui.retainedExecutions", "50").config("spark.sql.streaming.ui.retainedProgressUpdates", "50")
         .config("spark.sql.streaming.ui.retainedQueries", "20"))
    if os.environ.get("MINIO_STREAMING_KEY"):
        b = (b.config("spark.hadoop.fs.s3a.endpoint", env("MINIO_ENDPOINT", "http://minio:9000"))
             .config("spark.hadoop.fs.s3a.access.key", os.environ["MINIO_STREAMING_KEY"])
             .config("spark.hadoop.fs.s3a.secret.key", os.environ.get("MINIO_STREAMING_SECRET", ""))
             .config("spark.hadoop.fs.s3a.path.style.access", "true")
             .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem"))
    return b.getOrCreate()


# ------------------------------------------------------------------ lecture et enveloppe

ENVELOPE = "event_id string, event_type string, event_time string, payload string"


def kafka_stream(spark: SparkSession, topic: str) -> DataFrame:
    """Messages bruts d'un topic : value (texte), partition, offset. Les offsets sont dans le checkpoint de la requête."""
    return (spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", env("KAFKA_BOOTSTRAP", "kafka:9092"))
            .option("subscribe", topic)
            .option("startingOffsets", "earliest")          # première exécution : tout l'historique retenu
            .option("kafka.isolation.level", "read_committed")
            .option("failOnDataLoss", "false")              # rétention dépassée pendant un arrêt : on continue
            .option("maxOffsetsPerTrigger", env("STREAMING_MAX_OFFSETS", "20000"))   # rattrapage par lots bornés
            .load()
            .select(F.col("value").cast("string").alias("value"), "partition", "offset"))


def parse(raw: DataFrame) -> DataFrame:
    """Ajoute les champs de l'enveloppe et _reason (null si le message est valide). Accepte un DataFrame avec « value »."""
    cols = raw.columns
    j = F.from_json("value", ENVELOPE)
    df = raw.select(*cols, j.alias("_e"))
    readable = F.get_json_object("value", "$").isNotNull()
    payload_obj = F.col("_e.payload").startswith("{")
    t = F.to_timestamp(F.col("_e.event_time"))
    return (df.select(*cols,
                      F.col("_e.event_id").alias("event_id"), F.col("_e.event_type").alias("event_type"),
                      t.alias("event_time"), F.col("_e.payload").alias("payload"),
                      F.when(~readable, F.lit("JSON illisible"))
                      .when(F.col("_e.event_id").isNull() | t.isNull() | F.col("_e.payload").isNull() | ~payload_obj,
                            F.lit("champ obligatoire manquant (event_id, event_time ou payload)"))
                      .alias("_reason")))


def valid(raw: DataFrame) -> DataFrame:
    """Événements valides seulement (les autres partent en DLQ par la requête dead_letters)."""
    return parse(raw).where(F.col("_reason").isNull()).drop("_reason")


def dead_letters(raw: DataFrame) -> DataFrame:
    """Messages rejetés, au format DLQ : {"reason": ..., "raw": ...}."""
    return (parse(raw).where(F.col("_reason").isNotNull())
            .select(F.to_json(F.struct(F.col("_reason").alias("reason"), F.col("value").alias("raw"))).alias("value")))


def text(field: str) -> Column:
    return F.get_json_object("payload", f"$.{field}")


def num(field: str) -> Column:
    """Champ numérique du payload, 0 s'il est absent (comme EventEnvelope.number)."""
    return F.coalesce(F.get_json_object("payload", f"$.{field}").cast("long"), F.lit(0).cast("long"))


def has(field: str) -> Column:
    return F.get_json_object("payload", f"$.{field}").isNotNull()


def epoch_ms(c: Column) -> Column:
    """Horodatage Spark en millisecondes depuis l'époque (entier)."""
    return (F.unix_micros(c) / 1000).cast("long")


# ------------------------------------------------------------------ alertes

def alert_id(alert_type: str, subject: str, trigger: str) -> str:
    return hashlib.sha1(f"{alert_type}|{subject}|{trigger}".encode("utf-8")).hexdigest()


def alert(alert_type: str, severity: str, subject: str, trigger: str, message: str, event_time_ms: int) -> dict:
    """Alerte écrite dans analytics.alerts et watchstore.alerts.v1. Identifiant déterministe : un rejeu ne duplique rien."""
    return {"alert_id": alert_id(alert_type, subject, trigger), "alert_type": alert_type, "severity": severity,
            "subject_id": subject, "message": message, "event_time_ms": int(event_time_ms)}


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def alert_json(a: dict) -> str:
    """JSON de l'alerte en camelCase (alertId, alertType...) : lu par le lake (raw/alerts)."""
    return json.dumps({"alertId": a["alert_id"], "alertType": a["alert_type"], "severity": a["severity"],
                       "subjectId": a["subject_id"], "message": a["message"], "eventTime": iso(a["event_time_ms"])},
                      ensure_ascii=False)


def round_half_up(x: float, digits: int) -> float:
    """Arrondi demi vers le haut, pas l'arrondi bancaire de Python."""
    f = 10 ** digits
    return math.floor(x * f + 0.5) / f


def minute_end(ms: int) -> int:
    return (ms // MINUTE_MS + 1) * MINUTE_MS


# ------------------------------------------------------------------ sinks

class PostgresSink:
    """Écritures idempotentes dans le schéma analytics par JDBC (pilote PostgreSQL de SPARK_PACKAGES), depuis le driver.

    Les résultats d'un micro-lot sont petits (quelques lignes) : pas besoin de distribuer l'écriture. L'idempotence vient
    du SQL (ON CONFLICT) : rejouer un micro-lot après une panne réécrit les mêmes valeurs.
    """

    KPI = ("INSERT INTO kpi_windows (window_start, window_end, metric, value, batch_id) VALUES (?,?,?,?,?) "
           "ON CONFLICT (window_start, metric) DO UPDATE SET value = EXCLUDED.value, batch_id = EXCLUDED.batch_id, computed_at = now()")
    FILL = ("INSERT INTO warehouse_fill (warehouse_id, window_start, units, capacity, fill_pct, status) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT (warehouse_id, window_start) DO UPDATE SET units = EXCLUDED.units, capacity = EXCLUDED.capacity, "
            "fill_pct = EXCLUDED.fill_pct, status = EXCLUDED.status")
    ALERT = ("INSERT INTO alerts (alert_id, alert_type, severity, subject_id, message, event_time) VALUES (?,?,?,?,?,?) "
             "ON CONFLICT (alert_id) DO NOTHING")

    def __init__(self, spark: SparkSession):
        self.spark = spark
        self.url = env("ANALYTICS_JDBC_URL", "jdbc:postgresql://postgres:5432/watchstore?currentSchema=analytics")
        self.user = env("ANALYTICS_DB_USER", "svc_analytics")
        self.password = env("ANALYTICS_DB_PWD", "")

    def _run(self, sql: str, rows: list) -> None:
        """rows : listes de valeurs ; Ts(ms) pour un horodatage, int pour un entier, float, str."""
        if not rows:
            return
        jvm = self.spark.sparkContext._jvm
        # Pilote instancié directement : chargé par --packages, il n'est pas visible de java.sql.DriverManager
        props = jvm.java.util.Properties()
        props.setProperty("user", self.user)
        props.setProperty("password", self.password)
        conn = jvm.org.postgresql.Driver().connect(self.url, props)
        try:
            conn.setAutoCommit(False)
            ps = conn.prepareStatement(sql)
            for values in rows:
                for i, v in enumerate(values, 1):
                    if isinstance(v, Ts):
                        ps.setTimestamp(i, jvm.java.sql.Timestamp(v.ms))
                    elif isinstance(v, bool) or v is None:
                        raise ValueError(f"valeur non prise en charge : {v!r}")
                    elif isinstance(v, int):
                        ps.setLong(i, v)
                    elif isinstance(v, float):
                        ps.setDouble(i, v)
                    else:
                        ps.setString(i, str(v))
                ps.addBatch()
            ps.executeBatch()
            conn.commit()     # tout le micro-lot ou rien
        finally:
            conn.close()

    def upsert_kpis(self, rows: list, batch_id: int) -> None:
        """rows : (window_start_ms, window_end_ms, metric, value)."""
        self._run(self.KPI, [[Ts(r[0]), Ts(r[1]), r[2], float(r[3]), int(batch_id)] for r in rows])

    def upsert_fills(self, rows: list) -> None:
        """rows : dict warehouse_id, window_start_ms, units, capacity, fill_pct, status."""
        self._run(self.FILL, [[f["warehouse_id"], Ts(f["window_start_ms"]), int(f["units"]), int(f["capacity"]), float(f["fill_pct"]), f["status"]]
                              for f in rows])

    def insert_alerts(self, alerts: list) -> None:
        self._run(self.ALERT, [[a["alert_id"], a["alert_type"], a["severity"], a["subject_id"], a["message"], Ts(a["event_time_ms"])]
                               for a in alerts])


class Ts:
    """Horodatage (ms depuis l'époque) à lier comme java.sql.Timestamp."""

    def __init__(self, ms: int):
        self.ms = int(ms)


class StateFiles:
    """État des règles séquentielles (seuil franchi, historique par client...) : un fichier JSON par micro-lot.

    load(batch_id) lit l'état du dernier micro-lot terminé AVANT batch_id ; save(batch_id, état) écrit <batch_id>.json.
    Un micro-lot rejoué après une panne (même batch_id, mêmes offsets) repart donc du même état : résultat identique.
    Stockage : <checkpoint>/<requête>/state sur MinIO (S3A) ou un dossier local (tests). Les 10 derniers sont gardés.
    """

    KEEP = 10

    def __init__(self, spark: SparkSession, directory: str):
        self.spark, self.dir = spark, directory.rstrip("/")

    def _fs(self):
        jvm = self.spark.sparkContext._jvm
        path = jvm.org.apache.hadoop.fs.Path(self.dir)
        return jvm, path, path.getFileSystem(self.spark.sparkContext._jsc.hadoopConfiguration())

    def _versions(self) -> list:
        jvm, path, fs = self._fs()
        if not fs.exists(path):
            return []
        out = []
        for st in fs.listStatus(path):
            name = st.getPath().getName()
            if name.endswith(".json") and name[:-5].isdigit():
                out.append(int(name[:-5]))
        return sorted(out)

    def load(self, batch_id: int) -> dict:
        prior = [v for v in self._versions() if v < batch_id]
        if not prior:
            return {}
        jvm, path, fs = self._fs()
        stream = fs.open(jvm.org.apache.hadoop.fs.Path(path, f"{prior[-1]}.json"))
        try:
            return json.loads(jvm.org.apache.commons.io.IOUtils.toString(stream, "UTF-8"))
        finally:
            stream.close()

    def save(self, batch_id: int, state: dict) -> None:
        jvm, path, fs = self._fs()
        out = fs.create(jvm.org.apache.hadoop.fs.Path(path, f"{batch_id}.json"), True)
        try:
            out.write(bytearray(json.dumps(state, sort_keys=True).encode("utf-8")))
        finally:
            out.close()
        for v in self._versions():
            if v < batch_id - self.KEEP or v > batch_id:   # > batch_id : reste d'une exécution précédente (checkpoint effacé)
                fs.delete(jvm.org.apache.hadoop.fs.Path(path, f"{v}.json"), False)


def publish_alerts(spark: SparkSession, alerts: list) -> None:
    """Alertes vers watchstore.alerts.v1 (clé = alert_id). Au moins une fois : un consommateur dédoublonne par alertId."""
    if not alerts:
        return
    rows = [(a["alert_id"], alert_json(a)) for a in alerts]
    (spark.createDataFrame(rows, "key string, value string").write.format("kafka")
     .option("kafka.bootstrap.servers", env("KAFKA_BOOTSTRAP", "kafka:9092"))
     .option("topic", ALERTS_TOPIC).save())


class Context:
    """Ce dont une requête a besoin pour écrire : remplacé par un double en mémoire dans les tests."""

    def __init__(self, spark: SparkSession):
        self.spark = spark
        self.pg = PostgresSink(spark)

    def state(self, query: str) -> StateFiles:
        return StateFiles(self.spark, f"{checkpoint_root()}/{query}/state")

    def emit_alerts(self, alerts: list) -> None:
        """PostgreSQL d'abord (idempotent, lu par le Dashboard), Kafka ensuite."""
        if alerts:
            self.pg.insert_alerts(alerts)
            publish_alerts(self.spark, alerts)
            for a in alerts:
                log.info("alerte %s %s %s : %s", a["alert_type"], a["severity"], a["subject_id"], a["message"])


# ------------------------------------------------------------------ requêtes

class Query:
    """Une requête Structured Streaming : topic lu, transformation (DataFrame d'événements valides > résultat),
    mode de sortie et traitement de chaque micro-lot (handler(ctx, batch_df, batch_id), appelé par foreachBatch)."""

    def __init__(self, name: str, topic: str, build, handler, mode: str = "update", trigger: str = "10 seconds"):
        self.name, self.topic, self.build, self.handler, self.mode, self.trigger = name, topic, build, handler, mode, trigger

    def start(self, ctx: Context, raw: DataFrame, checkpoint: str | None = None, available_now: bool = False):
        """raw : messages bruts (colonne value, et partition/offset pour Kafka) ; renvoie la StreamingQuery démarrée.
        available_now : traite ce qui est disponible puis s'arrête (tests, reprise sur checkpoint)."""
        out = self.build(valid(raw))
        w = out.writeStream.queryName(self.name).outputMode(self.mode)
        w = w.trigger(availableNow=True) if available_now else w.trigger(processingTime=self.trigger)
        return (w.option("checkpointLocation", checkpoint or f"{checkpoint_root()}/{self.name}")
                .foreachBatch(lambda df, batch_id: self.handler(ctx, df, batch_id))
                .start())


def ordered_rows(df: DataFrame, *cols: str) -> list:
    """Lignes d'un micro-lot rapatriées sur le driver (volumes faibles), triées par heure métier puis arrivée Kafka."""
    sort = ["event_time"] + [c for c in ("partition", "offset") if c in df.columns]
    return [r.asDict() for r in df.select(*cols, *[c for c in sort if c not in cols]).orderBy(*sort).collect()]


def arrival(df: DataFrame) -> list:
    """Colonnes d'ordre d'arrivée Kafka présentes (absentes avec une source de fichiers, dans les tests)."""
    return [c for c in ("partition", "offset") if c in df.columns]
