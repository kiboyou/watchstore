# data/ : la couche données (Kafka, Spark, lakehouse, bases)

## 1. Présentation et rôle

Dans le découpage Market, les services métier (`services/`) répondent aux requêtes et **Kafka relie les données**.
Ce dossier regroupe tout ce qui transporte, calcule, stocke et restitue ces données :

| Dossier | Rôle | Profil | README |
|---|---|---|---|
| `kafka/` | Kafka (KRaft) et Debezium : outbox PostgreSQL et change stream MongoDB vers les topics | `stream` | [kafka/README.md](kafka/README.md) |
| `spark/` | Image Spark commune (`watchstore/lake:dev`) au temps réel et au lakehouse | | [spark/README.md](spark/README.md) |
| `spark-streaming/` | Temps réel en PySpark Structured Streaming : 7 jobs, 12 requêtes, un seul driver | `stream` | [spark-streaming/README.md](spark-streaming/README.md) |
| `lakehouse/` | Lakehouse Delta sur MinIO, 4 zones (raw, staging, curated, consumption) | `lake` | [lakehouse/README.md](lakehouse/README.md) |
| `dashboard-api/` | API Dashboard (Python / FastAPI) : lit le schéma `analytics`, alertes SSE, santé | socle | [dashboard-api/README.md](dashboard-api/README.md) |
| `databases/` | PostgreSQL, MongoDB, Redis, MinIO, pgAdmin, Mongo Express | socle | [databases/README.md](databases/README.md) |
| `cron/` | Ofelia : jobs nocturnes du lake et maintenance PostgreSQL | `lake` | [cron/README.md](cron/README.md) |

Le conteneur de l'API Dashboard garde son nom d'hôte `dashboard` (`http://dashboard:8000`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  SVC["services/*<br/>(outbox)"] --> PG[("databases<br/>PostgreSQL, MongoDB")]
  PG -->|"Debezium"| K[["kafka"]]
  K --> SS["spark-streaming<br/>KPI, alertes"]
  SS -->|"upsert"| AN[("PostgreSQL analytics")]
  AN --> DA["dashboard-api"]
  DA -->|"REST, SSE"| UI["ui/console"]
  K --> LI["lakehouse<br/>lake-ingest"]
  LI --> MI[("MinIO<br/>raw, staging,<br/>curated, consumption")]
  CR["cron"] -->|"jobs nocturnes"| LB["lakehouse<br/>lake-batch"] --> MI
  IMG["spark/ (image)"] -.-> SS & LI & LB
```

## 3. Structure détaillée

```
data/
├── README.md
├── kafka/              compose.yaml, topics/, connect/
├── spark/              Dockerfile, run-job.sh (image commune)
├── spark-streaming/    compose.yaml, run_streaming.py, jobs/, tests/
├── lakehouse/          compose.yaml, jobs/, conf/, tests/
├── dashboard-api/      compose.yaml, Dockerfile, app/, tests/
├── databases/          compose.yaml, postgres/, mongo/, minio/, pgadmin/
└── cron/               ofelia.ini
```

Fichiers Compose de ce dossier, inclus par `docker-compose.yml` à la racine :

| Fichier | Conteneurs | Profil |
|---|---|---|
| `databases/compose.yaml` | `postgres`, `mongo`, `redis`, `minio`, `minio-init`, `pgadmin`, `mongo-express` | socle |
| `kafka/compose.yaml` | `kafka`, `kafka-init`, `kafka-connect`, `connect-init` | `stream` |
| `spark-streaming/compose.yaml` | `spark-streaming` (construit l'image `watchstore/lake:dev`) | `stream` |
| `lakehouse/compose.yaml` | `lake-ingest`, `lake-batch`, `cron` | `lake` |
| `dashboard-api/compose.yaml` | `dashboard` | socle |

Volumes nommés : `pgdata`, `mongodata`, `miniodata`, `pgadmindata`, `kafkadata`, `streaming-ivy`, `ivycache`. Ils
sont préfixés par le nom du projet (`watchstore_pgdata`...) et effacés par `make reset`.

## 4. Fonctionnement technique et fonctionnel

- **Outbox et CDC** : l'événement est écrit dans la même transaction que la donnée ; Debezium le publie dans
  `watchstore.<domaine>.v1` (ADR-018).
- **Temps réel** : Spark Structured Streaming lit `payments`, `inventory` et `clickstream`, écrit dans `analytics`
  (exactement une fois en effet, par upsert) et dans `watchstore.alerts.v1` (au moins une fois). Les KPI de la minute
  en cours sont écrits environ 10 s après un paiement (ADR-021).
- **Lakehouse** : `lake-ingest` recopie les topics en continu dans la zone raw ; les jobs nocturnes alimentent
  staging, curated et consumption (ADR-005, ADR-007).
- **Restitution** : l'API Dashboard ne calcule rien, elle lit `analytics` et pousse les alertes en SSE.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant P as payments (outbox)
  participant K as Kafka
  participant S as spark-streaming
  participant A as PostgreSQL analytics
  participant D as API Dashboard
  participant L as lake-ingest
  P->>K: payment_captured (Debezium)
  K-->>S: micro-lot toutes les 10 s
  S->>A: upsert kpi_windows
  D->>A: lecture
  K-->>L: même événement
  L->>L: Delta raw sur MinIO
```

## 6. Démarrage et exécution

```bash
make up            # databases + dashboard-api (socle)
make up-stream     # + kafka, spark-streaming
make up-lake       # + lakehouse et cron (exige stream)
make up-all        # tout
```

Mémoire bornée (règle du dépôt) : Kafka `-Xmx512m`, Debezium `-Xmx512m`, `spark-streaming` `mem_limit: 1536m`
(tas 768m), `lake-ingest` 512m, `lake-batch` 1g, MongoDB `--wiredTigerCacheSizeGB 0.25`.

## 7. Exemples pratiques

```bash
docker compose --profile stream exec spark-streaming curl -s localhost:9108/status
docker compose exec postgres psql -U postgres -d watchstore -c \
  "SELECT metric, max(window_start), sum(value) FROM analytics.kpi_windows GROUP BY 1"
make lake-job j="curated.py"
```

| Besoin | Où |
|---|---|
| Ajouter un topic | `kafka/topics/topics.txt` |
| Changer un seuil d'alerte | `.env` (`ALERT_*`), référence dans `spark-streaming/alert_rules.yaml` |
| Ajouter un job temps réel | `spark-streaming/jobs/` |
| Ajouter une table au lake | `lakehouse/jobs/`, `lakehouse/conf/` |
| Changer le planning nocturne | `cron/ofelia.ini` |

## 8. Guide de navigation et de maintenance

- Le profil `lake` exige `stream` : `lake-ingest` dépend de `kafka-init`.
- Le code Spark (temps réel et lake) est copié dans l'image : après modification, reconstruire
  (`docker compose --profile stream build spark-streaming`).
- Chemin complet d'un événement, topics, fenêtres et dépannage : [docs/FLUX.md](../docs/FLUX.md).

---
Liens : [README racine](../README.md) · [kafka](kafka/README.md) · [spark](spark/README.md) ·
[spark-streaming](spark-streaming/README.md) · [lakehouse](lakehouse/README.md) · [dashboard-api](dashboard-api/README.md) ·
[databases](databases/README.md) · [cron](cron/README.md)
