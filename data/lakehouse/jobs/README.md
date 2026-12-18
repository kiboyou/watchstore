# data/lakehouse/jobs : jobs PySpark du lakehouse

## 1. Présentation et rôle

Chaque fichier est un job lancé seul par `spark-submit` (via `data/spark/run-job.sh`), sauf
`common.py` et `quality.py` qui sont des modules partagés. Ensemble, ils font passer les données de Kafka
et des bases opérationnelles jusqu'aux tables de consommation, en Delta Lake sur MinIO.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  K[["Kafka"]] --> RI["raw_ingest.py"]
  RI --> RAW[("raw")]
  PG[("PostgreSQL")] --> ER["extract_reference.py"]
  MG[("MongoDB")] --> ER
  RAW --> ST["staging.py"]
  ER --> CUR[("curated dims")]
  ST --> STG[("staging / quarantine")]
  STG --> CU["curated.py"] --> CUR2[("curated faits + dim_date")]
  CUR2 --> CO["consumption.py"] --> CONS[("consumption")]
  MA["maintenance.py"] -.->|"OPTIMIZE / VACUUM"| RAW & STG & CUR & CUR2 & CONS
  TT["time_travel_demo.py"] -.->|"RESTORE"| CUR2
  CR["catalog_refresh.py"] -.->|"history()"| CUR2
  COM["common.py"] -.-> RI & ER & ST & CU & CO & MA & TT & CR
  Q["quality.py"] -.-> ST & ER
```

Déclenchés par : conteneur `lake-ingest` (`raw_ingest.py`, en continu), `cron` Ofelia (jobs nocturnes),
`make lake-job` / `make restore-lake` (à la main). Protocoles : Kafka, S3A (MinIO), JDBC, MongoDB, HTTP (Pushgateway).

## 3. Structure détaillée

```
jobs/
├── __init__.py            paquet (pour les tests uniquement)
├── common.py              session Spark, chemins des zones, métriques
├── quality.py             moteur de règles de qualité
├── raw_ingest.py          Kafka > raw (continu)
├── extract_reference.py   PostgreSQL + MongoDB > curated dims
├── staging.py             raw > staging + quarantine
├── curated.py             staging > curated
├── consumption.py         curated > consumption
├── maintenance.py         OPTIMIZE + VACUUM
├── catalog_refresh.py     catalogue HTML
├── time_travel_demo.py    historique et RESTORE
└── README.md
```

| Fichier | Type | Entrées | Sorties |
|---|---|---|---|
| `__init__.py` | paquet vide | — | permet `from jobs import quality` dans les tests |
| `common.py` | module | `TZ`, `MINIO_*`, `SPARK_SHUFFLE_PARTITIONS`, `PUSHGATEWAY` | `spark(app)`, `ZONES`, `LAKE`, `CHECKPOINTS`, `push_success()` |
| `quality.py` | module | `conf/quality_rules.yaml`, tables de référence curated | `split()` → valides, rejetés, rapport |
| `raw_ingest.py` | **job continu** | 8 topics `watchstore.*.v1` | `raw/kafka/<topic>/` (append, `ingest_date`) |
| `extract_reference.py` | job 00:30 | `inventory.warehouses` (JDBC), `catalog.products` (MongoDB) | `curated/dim_warehouses`, `curated/dim_products`, `quarantine/dim_products` |
| `staging.py <entité> [--date]` | job 00:45–01:00 | `raw/kafka/watchstore.<entité>.v1` (ingest_date) | `staging/<entité>`, `quarantine/<entité>` (process_date) |
| `curated.py [--date]` | job 01:10 | `staging/orders`, `inventory`, `shipments` | `fact_orders`, `fact_order_lines`, `fact_stock_snapshots`, `fact_shipments`, `dim_date` |
| `consumption.py [--date]` | job 01:40 | `curated/fact_stock_snapshots`, `fact_orders` | `consumption/warehouse_fill_rate`, `daily_sales` (day) |
| `maintenance.py` | job 03:30 | toutes les tables Delta : 8 raw (`raw_ingest.TOPICS`), 4 staging + 5 quarantine, 7 curated, 2 consumption | compaction, purge des fichiers > 7 j |
| `catalog_refresh.py` | job 04:00 | `conf/catalog.yaml`, historique Delta | `/opt/lake/out/catalog.html` (= `docs/lake/out/catalog.html`) |
| `time_travel_demo.py [version]` | démo | `curated/fact_stock_snapshots` | affichage de l'historique, RESTORE |

## 4. Fonctionnement technique et fonctionnel

- **`raw_ingest.py`** : `readStream` Kafka (`startingOffsets=earliest` au premier démarrage, `read_committed`,
  `failOnDataLoss=false`), colonnes `key`, `value`, `topic`, `partition`, `offset`, `kafka_ts`, `ingested_at`,
  `ingest_date` ; `writeStream` Delta append, trigger 1 min, checkpoint par topic → exactly-once dans raw.
- **`staging.py`** : décode l'enveloppe, `dropDuplicates(["event_id"])`, extrait par entité :
  orders (`order_id`, `total_cents`, `status`, `lines`, `customer_key`), inventory (`snapshot_time`, `on_hand`,
  `reserved`, `available`, `capacity_units`), payments (`amount_cents`, `refusal_reason`), shipments (`shipped_at`,
  `order_ref`, `destination_country`, `lines`, `customer_key`). Pseudonymisation HMAC-SHA256 (`PII_HASH_SECRET`,
  identifiant normalisé en minuscules). Écriture `replaceWhere process_date` + `mergeSchema`. Topic vide → tables vides créées.
- **`curated.py`** : `fact_orders` = dernier `order_created` + dernier statut connu (`max_by`) ; `fact_order_lines`
  = `posexplode(lines)`, `line_total_cents` ; `fact_stock_snapshots` = un événement de stock par ligne ;
  `fact_shipments` = nombre de lignes, unités, `hours_to_ship` (jointure `fact_orders`) ; `dim_date` = année − 2 à
  année + 1, noms français, semaine ISO, week-end, Black Friday. `MERGE` sur `order_id`, `order_id + line_no`, `event_id`.
- **`consumption.py`** : dernier instantané par produit et entrepôt du jour → `units / capacity`, statut
  `saturation_proche` ≥ 90 % ; ventes = commandes au statut `paid` créées le jour traité.
- **`quality.py`** : voir [conf/README.md](../conf/README.md).

## 5. Flux de données et interactions

Une commande : `order_created` (Kafka) → raw (`ingest_date` J) → nuit J+1 00:45 staging (`customer_key`, contrôle
qualité) → 01:10 `fact_orders` + `fact_order_lines` → 01:40 `daily_sales` si payée. Chaque job batch appelle
`push_success(job, compteurs)` après écriture.

## 6. Démarrage et exécution

```bash
make lake-job j="staging.py payments --date 2026-11-03"   # = docker compose exec lake-batch ./run-job.sh ...
make restore-lake VERSION=5
docker compose --profile stream --profile lake restart lake-ingest   # relancer l'ingestion continue
```

Variables : `TZ`, `MINIO_ENDPOINT`, `MINIO_LAKE_KEY`, `MINIO_LAKE_SECRET`, `PII_HASH_SECRET`, `BACKUP_DB_PWD`,
`MONGO_BACKUP_URI`, `PUSHGATEWAY`, `SPARK_SHUFFLE_PARTITIONS` (tableau des défauts dans [../README.md](../README.md)).
Le répertoire de travail doit être `/opt/lake` (chemins `conf/…` relatifs).

## 7. Exemples pratiques

```bash
make lake-job j="extract_reference.py"
# extract-reference : {'read': 34, 'valid': 34, 'rejected': 0, 'warned': 0}
make lake-job j="curated.py --date 2026-11-03"
# curated 2026-11-03 : {'order_lines': …, 'orders': …, 'stock_snapshots': …, 'shipments': …, 'dates': 1461}
```

(`dates` : 4 années civiles, de l'année traitée − 2 à l'année traitée + 1 ; les nombres sont des exemples de format.)

Quel fichier ouvrir pour… pseudonymisation : `staging.py` (`pseudonymize`) ; seuil de saturation :
`consumption.py` (`THRESHOLD_PCT`) ; calendrier : `curated.py` (`dim_date`) ; durée de rétention du time travel :
`maintenance.py` (`vacuum(168)`).

## 8. Guide de navigation et de maintenance

- Nouveau topic : `TOPICS` (`raw_ingest.py`, repris automatiquement par `maintenance.py`), entrée `catalog.yaml`,
  puis redémarrer `lake-ingest`. Nouvelle table curated ou consumption : l'ajouter à `CURATED` / `CONSUMPTION`
  (`maintenance.py`) ; `tests/test_maintenance.py` échoue si une table du catalogue n'est pas maintenue.
- Nouvelle entité staging : branche dans `staging.py`, clé dans `DATASETS`, section dans `quality_rules.yaml`,
  ligne dans `data/cron/ofelia.ini`.
- Compatibilité Python 3.8 (image Spark) : pas de `match`, annotations différées (`from __future__ import annotations`).
- Imports absolus (`from common import …`) : `spark-submit jobs/x.py` met `jobs/` dans le chemin.
- Logs : `docker compose logs -f lake-ingest`, `docker compose logs cron` ; métriques dans Prometheus
  (`watchstore_batch_last_success_timestamp_seconds`).

---

Liens : [README parent (data/lakehouse/)](../README.md) · [conf/](../conf/README.md) · [tests/](../tests/README.md)
