# Lakehouse (Python / PySpark + Delta Lake sur MinIO)

| Job | Quand | Rôle |
|---|---|---|
| `jobs/raw_ingest.py` | en continu (conteneur lake-ingest, micro-lot d'une minute) | Kafka > raw |
| `jobs/extract_reference.py` | cron 00:30 | PostgreSQL et MongoDB > dim_warehouses, dim_products (règles `dim_products`) |
| `jobs/staging.py <orders\|inventory\|payments\|shipments>` | cron 00:45 à 01:00 | raw > staging, qualité, quarantaine, pseudonymisation de `customer_id` |
| `jobs/curated.py` | cron 01:10 | staging > curated : fact_orders, fact_order_lines, fact_stock_snapshots, fact_shipments (MERGE idempotent), dim_date |
| `jobs/consumption.py` | cron 01:40 | curated > consumption (remplissage, ventes) |
| `jobs/maintenance.py` | cron 03:30 | OPTIMIZE et VACUUM |
| `jobs/catalog_refresh.py` | cron 04:00 | catalogue de données (`conf/catalog.yaml`) > `docs/lake/out/catalog.html` |
| `jobs/time_travel_demo.py` | soutenance | historique et retour à une version |

Zones et règles de passage : [`docs/lake/zones.md`](../../docs/lake/zones.md). Planning : `data/cron/ofelia.ini`
(heure locale, `TZ` du `.env`). Les jobs batch traitent la journée de la veille (`--date`) et poussent une
métrique de succès vers la Pushgateway ; sans le profil `obs`, ils réussissent quand même (avertissement dans le log).

## 1. Présentation et rôle

`data/lakehouse/` est le **volet 2** de WatchStore : la mémoire longue et le modèle analytique. Il recopie en continu
les topics Kafka dans une zone **raw** (Delta Lake sur MinIO), puis des jobs nocturnes PySpark nettoient,
contrôlent, pseudonymisent et modélisent les données jusqu'à des tables prêtes à l'usage.

Choix : [ADR-005](../../docs/adr/adr-005.md) (Delta Lake sur MinIO), [ADR-006](../../docs/adr/adr-006.md) (catalogue
déclaratif), [ADR-007](../../docs/adr/adr-007.md) (Kappa pragmatique : raw permet de tout rejouer),
[ADR-008](../../docs/adr/adr-008.md) (Spark pour le lake), [ADR-014](../../docs/adr/adr-014.md) (cron Ofelia).

Fonctionnalités : ingestion continue exactly-once, qualité de données déclarative avec quarantaine,
pseudonymisation RGPD (`customer_key`), modèle en étoile (faits + dimensions), tables de consommation,
catalogue HTML, maintenance Delta (OPTIMIZE / VACUUM) et **time travel** (lecture et restauration d'une version).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  K[["Kafka<br/>8 topics watchstore.*.v1"]] -->|"Structured Streaming<br/>read_committed"| RI["raw_ingest.py<br/>(lake-ingest)"]
  RI --> RAW[("raw<br/>Delta / MinIO")]
  PG[("PostgreSQL<br/>inventory.warehouses")] -->|"JDBC backup_ro"| ER["extract_reference.py"]
  MG[("MongoDB<br/>catalog.products")] -->|"connecteur Spark"| ER
  ER --> CUR
  RAW --> ST["staging.py"] --> STG[("staging")]
  ST --> Q[("quarantine")]
  STG --> CU["curated.py"] --> CUR[("curated")]
  CUR --> CO["consumption.py"] --> CONS[("consumption")]
  CRON["cron (Ofelia)<br/>data/cron/ofelia.ini"] -->|"docker exec lake-batch"| ER & ST & CU & CO
  ST & CU & CO & ER -->|"HTTP push"| PGW["Pushgateway (profil obs)"]
  CAT["catalog_refresh.py"] -->|"fichier monté"| HTML["docs/lake/out/catalog.html"]
```

| Sens | Avec qui | Protocole | Détail |
|---|---|---|---|
| Entrant | Kafka (`KAFKA_BOOTSTRAP`, `kafka:9092`) | Kafka, `read_committed` | `orders`, `payments`, `inventory`, `shipments`, `clickstream`, `catalog`, `audit`, `alerts` |
| Entrant | PostgreSQL | JDBC, rôle `backup_ro` | `inventory.warehouses` |
| Entrant | MongoDB (`rs0`) | connecteur MongoDB Spark, utilisateur `backup` | `catalog.products` |
| Sortant | MinIO | S3A | bucket `watchstore-lake` (tables), `watchstore-checkpoints/lake` (checkpoints streaming) |
| Sortant | Pushgateway | HTTP | `watchstore_batch_last_success_timestamp_seconds`, `watchstore_batch_rows` |
| Sortant | fichier | volume `./docs/lake/out` | `catalog.html` |
| Déclenché par | `cron` (Ofelia) | `docker exec` (`job-exec`) | conteneur `watchstore-lake-batch-1` |

Le lake est indépendant de Spark Structured Streaming : il consomme les mêmes topics avec ses propres checkpoints.

## 3. Structure détaillée

```
data/lakehouse/
├── README.md
├── pyproject.toml          dépendances, extra dev, pythonpath des tests
├── conf/
│   ├── catalog.yaml        catalogue de données (16 jeux)
│   └── quality_rules.yaml  règles de qualité par jeu
├── jobs/
│   ├── __init__.py  common.py  quality.py
│   ├── raw_ingest.py  extract_reference.py  staging.py  curated.py  consumption.py
│   └── maintenance.py  catalog_refresh.py  time_travel_demo.py
└── tests/
    └── test_quality.py
```

| Fichier / dossier | Rôle |
|---|---|
| `pyproject.toml` | Projet `watchstore-lake` : pyspark 3.5.2, delta-spark 3.2.0, pyyaml, prometheus-client ; extra `dev` (pytest, ruff, chispa). Sert à la CI et aux tests ; l'image Spark installe ses propres paquets. |
| `conf/` | Configuration déclarative (catalogue, qualité). Voir [conf/README.md](conf/README.md). |
| `jobs/` | Les jobs PySpark (**points d'entrée** : un fichier = un job) et leurs modules communs. Voir [jobs/README.md](jobs/README.md). |
| `tests/` | Test unitaire du moteur de qualité. Voir [tests/README.md](tests/README.md). |

Fichiers liés hors du dossier : `data/spark/Dockerfile` (image, `SPARK_PACKAGES`), `data/spark/run-job.sh`
(lanceur `spark-submit`), `data/lakehouse/compose.yaml` (conteneurs), `data/cron/ofelia.ini` (planning),
`docs/lake/out/catalog.html` (**généré**).

## 4. Fonctionnement technique et fonctionnel

### Zones (bucket `watchstore-lake`, format Delta)

| Zone | Chemin | Contenu | Écrit par | Passage vers la suivante |
|---|---|---|---|---|
| raw | `raw/kafka/<topic>/ingest_date=AAAA-MM-JJ` | message Kafka tel quel + `topic`, `partition`, `offset`, `kafka_ts`, `ingested_at` | `raw_ingest.py` (continu) | `staging.py` lit la partition `ingest_date` de la veille |
| staging | `staging/<orders\|inventory\|payments\|shipments>/process_date=…` | enveloppe décodée, typée, dédoublonnée sur `event_id`, `customer_key` à la place de `customer_id` | `staging.py` | lignes qui respectent toutes les règles bloquantes |
| quarantine | `quarantine/<entité>/` | lignes rejetées + `_violations` + `rejected_at` | `staging.py`, `extract_reference.py` | rejeu manuel (pas de job de rejeu) |
| curated | `curated/<table>/` | `fact_orders`, `fact_order_lines`, `fact_stock_snapshots`, `fact_shipments`, `dim_date`, `dim_warehouses`, `dim_products` | `curated.py`, `extract_reference.py` | `consumption.py` lit la journée traitée |
| consumption | `consumption/<usage>/day=…` | `warehouse_fill_rate`, `daily_sales` | `consumption.py` | fin de chaîne |

### Mécanismes clés

- **Ingestion continue exactly-once** : une requête Structured Streaming par topic, déclenchement toutes les
  minutes, écriture Delta en ajout seul, checkpoint par topic (`s3a://watchstore-checkpoints/lake/raw/<t>`).
- **Idempotence batch** : `staging.py` et `consumption.py` réécrivent la partition du jour (`replaceWhere`) ;
  `curated.py` fait des `MERGE` sur les clés naturelles ; `extract_reference.py` et `dim_date` réécrivent tout.
  Relancer un job ne crée pas de doublon.
- **Qualité** (`jobs/quality.py` + `conf/quality_rules.yaml`) : `not_null`, `range`, `allowed`, `unique`,
  `referential`, `freshness` ; règle bloquante → quarantaine, `blocking: false` → comptée (`warned`).
- **Pseudonymisation** : `customer_key = HMAC-SHA256(customer_id normalisé, PII_HASH_SECRET)` en staging ;
  `customer_id` ne quitte jamais raw.
- **Dates** : `ingest_date`, `process_date`, `dim_date` sont dans le fuseau `TZ` (session Spark, conteneurs `cron`,
  `lake-batch`, `lake-ingest`) : « hier » du cron = la même journée que les partitions.
- **Maintenance** : `OPTIMIZE` (compaction des petits fichiers du streaming) puis `VACUUM 168 h`, sur toutes les
  tables Delta (raw, staging, quarantine, curated, consumption ; liste `TABLES` de `maintenance.py`).
- **Time travel / restore** : `time_travel_demo.py` affiche l'historique de `curated/fact_stock_snapshots`, lit une
  version (`versionAsOf`) et la restaure (`restoreToVersion`), possible tant que VACUUM n'a pas supprimé ses fichiers (7 j).
- **Métriques** : `push_success` après écriture ; alerte Prometheus `BatchJobNotSucceeded` si pas de succès depuis 26 h.

### Planning nocturne (`data/cron/ofelia.ini`, heure locale)

| Heure | Job | Commande |
|---|---|---|
| 00:30 | `extract-reference` | `./run-job.sh extract_reference.py` |
| 00:45 / 00:50 / 00:55 / 01:00 | `staging-*` | `./run-job.sh staging.py <orders\|inventory\|payments\|shipments> --date $(date -d yesterday +%F)` |
| 01:10 | `curated` | `./run-job.sh curated.py --date <hier>` |
| 01:40 | `consumption` | `./run-job.sh consumption.py --date <hier>` |
| 03:30 | `maintenance` | `./run-job.sh maintenance.py` |
| 04:00 | `catalog-refresh` | `./run-job.sh catalog_refresh.py` |

Rien entre 02:00 et 03:00 (changement d'heure). L'enchaînement repose sur les horaires, pas sur des dépendances.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant K as Kafka orders.v1
  participant RI as raw_ingest (continu)
  participant R as raw (Delta)
  participant C as cron Ofelia
  participant S as staging.py
  participant CU as curated.py
  participant CO as consumption.py
  K->>RI: micro-lot toutes les minutes
  RI->>R: append, partition ingest_date
  C->>S: 00:45 staging.py orders --date hier
  S->>R: lecture ingest_date = hier
  S->>S: from_json, dropDuplicates(event_id), HMAC, règles
  S-->>S: staging/orders + quarantine/orders (replaceWhere)
  C->>CU: 01:10 curated.py --date hier
  CU-->>CU: MERGE fact_orders, fact_order_lines, fact_stock_snapshots, fact_shipments ; dim_date
  C->>CO: 01:40 consumption.py --date hier
  CO-->>CO: warehouse_fill_rate, daily_sales (replaceWhere day)
```

## 6. Démarrage et exécution

Prérequis : profils `stream` **et** `lake` (`lake-ingest` attend `kafka-init`), `.env` créé par `make init`.
Au premier lancement, `spark-submit` télécharge les paquets JVM (`SPARK_PACKAGES`) : accès Internet nécessaire.

| Commande | Effet |
|---|---|
| `make up-lake` | socle + streaming + `lake-ingest`, `lake-batch`, `cron` |
| `make lake-job j="staging.py orders --date 2026-11-02"` | lance un job dans `lake-batch` (`./run-job.sh`) |
| `make quality-report DAYS=7` | rapport de qualité conservé (`consumption/quality_report`) |
| `make restore-lake VERSION=12` | historique puis RESTORE de `curated/fact_stock_snapshots` |
| `ruff check lake && cd lake && pytest -q` | lint et tests (comme la CI, job `lake`) |

| Variable | Rôle | Défaut |
|---|---|---|
| `TZ` | fuseau des dates métier et du cron | `Europe/Paris` (`.env.example`) ; `UTC` dans le code si absente |
| `MINIO_ENDPOINT` | endpoint S3A | `http://minio:9000` |
| `MINIO_LAKE_KEY` / `MINIO_LAKE_SECRET` | identifiants S3A (= `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`) | `watchstore` / `CHANGE_ME` |
| `PII_HASH_SECRET` | clé HMAC de `customer_key` | `CHANGE_ME` (généré par `make init`) |
| `BACKUP_DB_PWD` | mot de passe du rôle PostgreSQL `backup_ro` | `CHANGE_ME` |
| `MONGO_BACKUP_URI` | URI MongoDB (construite avec `MONGO_BACKUP_PWD`) | `data/lakehouse/compose.yaml` |
| `KAFKA_BOOTSTRAP` | brokers Kafka lus par `raw_ingest.py` | `kafka:9092` (`.env.example` ; même défaut dans le code si absente) |
| `PUSHGATEWAY` | adresse de la Pushgateway | `pushgateway:9091` |
| `SPARK_SHUFFLE_PARTITIONS` | partitions de shuffle | `8` |
| `SPARK_IMAGE`, `OFELIA_VERSION` | images | `spark:3.5.2-python3`, `0.3.13` |

## 7. Exemples pratiques

```bash
# Rejouer toute la chaîne pour une journée
make lake-job j="extract_reference.py"
for e in orders inventory payments shipments; do make lake-job j="staging.py $e --date 2026-11-03"; done
make lake-job j="curated.py --date 2026-11-03"
make lake-job j="consumption.py --date 2026-11-03"
# staging orders 2026-11-03 : {'read': 412, 'valid': 410, 'rejected': 2, 'warned': 120}

# Retour à une version précédente
make restore-lake VERSION=3
# +-------+-----------------------+---------+ (5 dernières versions)
# Lignes à la version 3 : 1840
# Table restaurée à la version 3
```

Les nombres ci-dessus sont des exemples de format. En SQL Spark (session configurée comme `jobs/common.py`) :
``SELECT * FROM delta.`s3a://watchstore-lake/curated/fact_stock_snapshots` VERSION AS OF 12`` puis
``RESTORE TABLE delta.`s3a://watchstore-lake/curated/fact_stock_snapshots` TO VERSION AS OF 12``.

Fichiers Delta visibles dans la console MinIO : http://localhost:9001, bucket `watchstore-lake`.

| Pour… | Ouvrir |
|---|---|
| ajouter un topic archivé | `jobs/raw_ingest.py` (`TOPICS`, repris par `jobs/maintenance.py`) et `conf/catalog.yaml` |
| ajouter / changer une règle de qualité | `conf/quality_rules.yaml` (nouveau type : `jobs/quality.py`) |
| modifier le modèle curated | `jobs/curated.py` |
| déclarer une table au catalogue | `conf/catalog.yaml` |
| changer un horaire | `data/cron/ofelia.ini` |

## 8. Guide de navigation et de maintenance

- **Logs** : `docker compose logs -f lake-ingest` (ingestion), `docker compose logs cron` (sorties des jobs batch),
  ou Grafana / Loki. État des jobs : écran admin « Flux & orchestration » (`/v1/platform/pipeline`) et métriques Pushgateway.
- **Erreurs fréquentes** :
  - `KeyError: 'MINIO_LAKE_KEY'` ou `'PII_HASH_SECRET'` : job lancé hors conteneur ou `.env` incomplet.
  - Premier lancement lent ou en échec : téléchargement des paquets Maven (`/tmp/.ivy2`).
  - Staging vide : `--date` est la date d'**ingestion** dans raw, pas la date de l'événement.
  - `referential_dim_warehouses_skipped` dans le rapport : `extract_reference.py` n'a pas encore tourné.
  - Commande Ofelia sans argument : guillemets doubles retirés par Ofelia (format gcfg), garder des guillemets simples.
- **Pièges** : le code tourne sous Python 3.8 dans l'image Spark (d'où `from __future__ import annotations`) ;
  `conf/` est lu en chemin relatif depuis `/opt/lake` ; `time_travel_demo.py` s'exécute à l'import.
- **Pas encore fait** : ventes par marque et bilan Black Friday en consumption, rejeu de la quarantaine.

---

Liens : [README racine](../README.md) · [conf/](conf/README.md) · [jobs/](jobs/README.md) · [tests/](tests/README.md) ·
[docs/lake/zones.md](../../docs/lake/zones.md) · [docs/FLUX.md, section 12](../../docs/FLUX.md#12-data-lake)
