# PySpark + Delta Lake pour le lakehouse. Image officielle Apache Spark. Contexte = racine du dépôt.
# Utilisée par : lake-ingest et lake-batch (data/lakehouse/compose.yaml) et spark-streaming
#   (data/spark-streaming/compose.yaml, qui déclare le build), image watchstore/lake:dev.
# Contenu : delta-spark 3.2.0, pyyaml, prometheus-client (pip) ; data/lakehouse/ copié dans /opt/lake ; run-job.sh ;
#   data/spark-streaming/ (jobs temps réel) copié dans /opt/streaming.
# SPARK_PACKAGES : jars JVM résolus par spark-submit au premier lancement (cache /tmp/.ivy2) : Delta, Kafka,
#   hadoop-aws (S3A vers MinIO), JDBC PostgreSQL, connecteur MongoDB. Le premier job a donc besoin d'Internet.
# Exécution sous l'utilisateur spark, sans ENTRYPOINT : la commande vient de compose ou de make lake-job.
ARG SPARK_IMAGE=spark:3.5.2-python3
FROM ${SPARK_IMAGE}
USER root
# --no-deps : delta-spark tirerait pyspark depuis PyPI (plus de 300 Mo, compilé au build, autre version que le
# Spark de l'image). Inutile : spark-submit met déjà /opt/spark/python (pyspark de l'image) dans le PYTHONPATH.
RUN pip3 install --no-cache-dir --no-deps delta-spark==3.2.0 pyyaml prometheus-client 2>/dev/null \
 || pip3 install --no-cache-dir --no-deps --break-system-packages delta-spark==3.2.0 pyyaml prometheus-client
WORKDIR /opt/lake
COPY data/lakehouse/ ./
COPY data/spark/run-job.sh /opt/lake/run-job.sh
COPY data/spark-streaming/run_streaming.py /opt/streaming/run_streaming.py
COPY data/spark-streaming/jobs/ /opt/streaming/jobs/
RUN chmod +x /opt/lake/run-job.sh && mkdir -p /opt/lake/out /tmp/.ivy2 && chown -R spark:spark /opt/lake /opt/streaming /tmp/.ivy2
# Paquets JVM résolus au premier lancement : Kafka, Delta, S3A (MinIO/Silo), JDBC PostgreSQL, MongoDB
ENV SPARK_PACKAGES="io.delta:delta-spark_2.12:3.2.0,org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.2,org.apache.hadoop:hadoop-aws:3.3.4,org.postgresql:postgresql:42.7.4,org.mongodb.spark:mongo-spark-connector_2.12:10.4.0"
USER spark
ENTRYPOINT []
