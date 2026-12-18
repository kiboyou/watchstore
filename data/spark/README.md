# data/spark/ : image Spark commune au lakehouse et au temps réel

## 1. Présentation et rôle

Ce dossier contient la **seule image Spark** du projet, `watchstore/lake:dev`. Elle sert à deux usages :

- le **temps réel** : le conteneur `spark-streaming` (profil `stream`, `data/spark-streaming/compose.yaml`) lance
  PySpark Structured Streaming (`/opt/streaming/run_streaming.py`) ;
- le **lakehouse** : les conteneurs `lake-ingest` (ingestion continue de Kafka vers la zone raw) et `lake-batch`
  (conteneur au repos dans lequel le cron Ofelia et `make lake-job` lancent les jobs batch), profil `lake`,
  `data/lakehouse/compose.yaml`.

L'image est construite une seule fois, par le service `spark-streaming` (clé `build`). Les conteneurs du lake
réutilisent le même tag. Elle part de l'image officielle Apache Spark (les images Bitnami gratuites ne sont plus
publiées).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  LAKE["data/lakehouse/ (jobs, conf)"] --> IMG["data/spark/Dockerfile<br/>watchstore/lake:dev"]
  STR["data/spark-streaming/<br/>run_streaming.py, jobs/"] --> IMG
  RJ["run-job.sh"] --> IMG
  IMG --> SS["spark-streaming<br/>(profil stream)"]
  IMG --> ING["lake-ingest<br/>(profil lake)"]
  IMG --> BAT["lake-batch<br/>(profil lake)"]
  CRON["cron (Ofelia)"] -->|"docker exec ./run-job.sh"| BAT
  K[["Kafka"]] --> SS & ING
  SS -->|"JDBC upsert"| AN[("PostgreSQL analytics")]
  ING -->|"Delta raw"| MN[("MinIO watchstore-lake")]
  BAT -->|"Delta staging, curated, consumption"| MN
```

## 3. Structure détaillée

```
data/spark/
├── README.md
├── Dockerfile
└── run-job.sh
```

| Fichier | Rôle |
|---|---|
| `Dockerfile` | Base `${SPARK_IMAGE}` ; `pip3 install --no-deps delta-spark==3.2.0 pyyaml prometheus-client` (repli `--break-system-packages`) ; `data/lakehouse/` copié dans `/opt/lake` ; `run-job.sh` ; `data/spark-streaming/run_streaming.py` et `jobs/` copiés dans `/opt/streaming` ; dossiers `/opt/lake/out` et `/tmp/.ivy2` à l'utilisateur `spark` ; variable `SPARK_PACKAGES` ; `ENTRYPOINT []` |
| `run-job.sh` | `./run-job.sh <fichier de data/lakehouse/jobs> [arguments]` : `spark-submit` avec `--packages "$SPARK_PACKAGES"` |

`--no-deps` évite un second pyspark de plus de 300 Mo : celui de l'image suffit (`/opt/spark/python`).

## 4. Fonctionnement technique et fonctionnel

- **Jars JVM** : ils sont résolus par `spark-submit` au premier lancement puis gardés dans `/tmp/.ivy2`, monté sur un
  volume (`ivycache` pour le lake, `streaming-ivy` pour le temps réel).
  - Lake : `SPARK_PACKAGES` (Delta, Kafka, `hadoop-aws` pour S3A vers MinIO, JDBC PostgreSQL, connecteur MongoDB).
  - Temps réel : `STREAMING_PACKAGES` (Kafka, `hadoop-aws`, JDBC PostgreSQL), plus court, donc un démarrage plus rapide.
- **Commande** : `ENTRYPOINT []`, la commande vient de Compose.
  - `spark-streaming` : `spark-submit ... run_streaming.py` dans `/opt/streaming`.
  - `lake-ingest` : `./run-job.sh raw_ingest.py` si le fichier existe, sinon attente.
  - `lake-batch` : `sleep infinity`.
- **Mémoire** : mode local, le driver fait tout. `SPARK_DRIVER_MEMORY` vaut 768m pour `spark-streaming`
  (`mem_limit: 1536m`), 512m pour `lake-ingest` et 1g pour `lake-batch`.

## 5. Flux de données et interactions

- Temps réel : Kafka (payments, inventory, clickstream) vers `spark-streaming`, puis PostgreSQL `analytics` et
  `watchstore.alerts.v1`. Détail : [data/spark-streaming/README.md](../spark-streaming/README.md).
- Lake : Kafka vers `lake-ingest` (`raw_ingest.py`) vers `s3a://watchstore-lake/raw/...`. Chaque nuit, Ofelia lance
  dans `lake-batch` les jobs `extract_reference.py`, `staging.py`, `curated.py`, `consumption.py`, `maintenance.py`,
  `catalog_refresh.py` (planning dans `data/cron/ofelia.ini`). La page du catalogue est écrite dans `/opt/lake/out`,
  monté sur `docs/lake/out`.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `SPARK_IMAGE` (build) | image Spark officielle | `spark:3.5.2-python3` |
| `SPARK_PACKAGES` (image) | jars du lake | voir le Dockerfile |
| `SPARK_DRIVER_MEMORY` (compose) | tas de la JVM | 768m, 512m ou 1g selon le conteneur |

```bash
make up-stream                                      # construit l'image et lance spark-streaming
make up-lake                                        # profils stream + lake
make lake-job j="staging.py orders --date 2026-11-02"
make restore-lake VERSION=12                        # time_travel_demo.py
```

## 7. Exemples pratiques

```bash
docker compose --profile stream build spark-streaming      # reconstruit l'image (lake compris)
docker compose --profile stream --profile lake exec lake-batch ./run-job.sh curated.py
docker run --rm --entrypoint ls watchstore/lake:dev /opt/lake/jobs /opt/streaming/jobs
make logs s=lake-ingest            # « data/lakehouse/jobs/raw_ingest.py absent : en attente » si le job n'existe pas
```

## 8. Guide de navigation et de maintenance

- Nouveau job du lake ou du temps réel : le code est **copié** dans l'image, pas monté. Reconstruire l'image
  (`docker compose --profile stream build spark-streaming`) puis relancer les conteneurs.
- Nouveau connecteur JVM : `SPARK_PACKAGES` (lake) ou `STREAMING_PACKAGES` (temps réel, dans le compose).
- Nouvelle bibliothèque Python : ligne `pip3 install`. Le code doit rester compatible avec le Python de l'image.
- Piège : le premier lancement demande un accès Internet (résolution Maven des jars). Derrière un proxy, il échoue avec
  une erreur Ivy. Logs : `make logs s=spark-streaming`, `make logs s=lake-batch`, `docker compose logs cron`.

---
Liens : [README parent (data/)](../README.md) · [data/spark-streaming](../spark-streaming/README.md) ·
[data/lakehouse](../lakehouse/README.md) · [data/cron](../cron/README.md)
