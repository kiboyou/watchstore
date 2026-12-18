"""Configuration du service Dashboard (pydantic-settings : chaque champ est lu dans la variable d'environnement de même nom).

Entrées : PROMETHEUS_URL, KAFKA_CONNECT_URL, SPARK_STREAMING_URL, OFELIA_CONFIG, FRAUD_BLOCK_MINUTES ; DATABASE_URL,
  JWT_PUBLIC_KEY_PATH, OTLP_ENDPOINT, LOG_LEVEL viennent de BaseServiceSettings (libs/python/watchstore_common).
Sorties : l'objet settings partagé par main.py, les routers et les services.
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "dashboard"
    prometheus_url: str = "http://prometheus:9090"
    kafka_connect_url: str = "http://kafka-connect:8083"
    # Driver Spark Structured Streaming : /status (état des requêtes) servi par data/spark-streaming/jobs/monitoring.py
    spark_streaming_url: str = "http://spark-streaming:9108"
    ofelia_config: str = "/config/ofelia.ini"
    # Un client visé par une alerte de fraude critique est bloqué ce nombre de minutes (lu par la boutique)
    fraud_block_minutes: int = 30


settings = Settings()
