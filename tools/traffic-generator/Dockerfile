# Image du générateur de trafic de démonstration (service traffic-generator, profil demo, tools/compose.yaml).
# Contexte de build = tools/traffic-generator (et non la racine) : seuls les *.py de ce dossier sont copiés.
# Dépendances : httpx (API via Traefik), confluent-kafka (clickstream et comptage Kafka), asyncpg (lecture PostgreSQL).
# Commande par défaut : python generate.py (1 session/s). Les cibles make la remplacent :
#   make demo / demo-rupture / demo-refus  -> python generate.py --rate ... ; make check-counts -> python compare_counts.py
# Variables fournies par Compose : GATEWAY_URL, SVC_WEB_API_KEY, ANALYTICS_DSN, KAFKA_BOOTSTRAP.
# Argument de build : PYTHON_VERSION (passé par tools/compose.yaml depuis .env, comme les images des services).
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim
RUN pip install --no-cache-dir httpx==0.27.2 confluent-kafka==2.5.3 asyncpg==0.29.0
WORKDIR /app
COPY *.py ./
CMD ["python", "generate.py"]
