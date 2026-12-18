"""Point d'entrée du conteneur spark-streaming : UN SEUL driver Spark (mode local) pour tous les jobs temps réel.

Lancé par : spark-submit (data/spark-streaming/compose.yaml). Démarre les requêtes des 7 jobs (jobs.JOBS) et les 3
requêtes de dead letter queue, chacune avec son checkpoint s3a://watchstore-checkpoints/spark-streaming/<requête>.
Un seul topic Kafka lu par requête ; la mémoire du processus est fixée par SPARK_DRIVER_MEMORY.
Si une requête échoue, le processus s'arrête avec le code 1 : Docker le relance (restart: unless-stopped) et chaque
requête repart de son checkpoint (offsets Kafka et état).
"""
import logging
import sys

from jobs import JOBS, dead_letters
from jobs.common import Context, env, kafka_stream, spark_session
from jobs.monitoring import Monitor


def main() -> int:
    # Même format que les logs Log4j de Spark : un seul parseur (spark) dans Fluent Bit
    logging.basicConfig(level=env("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%y/%m/%d %H:%M:%S")
    logging.getLogger("py4j").setLevel(logging.WARNING)   # une ligne par rappel foreachBatch sinon
    log = logging.getLogger("watchstore.streaming")
    spark = spark_session()
    spark.sparkContext.setLogLevel("WARN")
    ctx = Context(spark)
    topics = {}
    for job in JOBS:
        for q in job.QUERIES:
            q.start(ctx, kafka_stream(spark, q.topic))
            topics[q.name] = q.topic
            log.info("requête %s démarrée (topic %s, mode %s, déclencheur %s)", q.name, q.topic, q.mode, q.trigger)
    for q in dead_letters.start({t: kafka_stream(spark, t) for t in dead_letters.TOPICS}):
        topics[q.name] = q.name.replace("dlq_", "watchstore.") + ".v1"
    monitor = Monitor(spark, topics)
    monitor.serve(int(env("STREAMING_METRICS_PORT", "9108")))
    try:
        spark.streams.awaitAnyTermination()
    except Exception as e:   # noqa: BLE001 : on journalise la cause puis on laisse Docker relancer
        log.error("une requête s'est arrêtée : %s", e)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
