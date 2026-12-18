# Organisation du lakehouse (MinIO, bucket watchstore-lake, format Delta Lake)

| Zone | Chemin | Contenu | Format | Écrit par | Règle de passage vers la zone suivante |
|---|---|---|---|---|---|
| raw | s3a://watchstore-lake/raw/kafka/<topic>/ingest_date=YYYY-MM-DD | Messages Kafka tels quels + métadonnées d'ingestion (offset, partition, ingested_at) | Delta (append-only) | raw_ingest.py (PySpark en continu, micro-lot toutes les minutes) | Chaque nuit, staging.py lit la partition `ingest_date` de la veille |
| staging | s3a://watchstore-lake/staging/<orders\|inventory\|payments\|shipments>/ | Données typées, dédoublonnées sur event_id, `customer_id` remplacé par `customer_key` (HMAC-SHA256 avec `PII_HASH_SECRET`) | Delta, partitionné par process_date | staging.py (cron nocturne) | Une ligne passe en staging si toutes les règles de qualité bloquantes sont respectées ; sinon elle va en quarantaine |
| quarantine | s3a://watchstore-lake/quarantine/<entité>/ | Lignes rejetées + règles violées (`_violations`) + `rejected_at` | Delta | staging.py, extract_reference.py (dim_products) | À rejouer à la main après correction (pas de job de rejeu ; rien n'est supprimé) |
| curated | s3a://watchstore-lake/curated/<modèle>/ | Modèle propre : fact_orders, fact_order_lines, fact_stock_snapshots, fact_shipments, dim_products, dim_warehouses, dim_date | Delta ; faits partitionnés par process_date | curated.py (faits, dim_date), extract_reference.py (dim_products, dim_warehouses) | consumption.py lit la journée traitée une fois curated.py passé (enchaînement par horaires du cron) |
| consumption | s3a://watchstore-lake/consumption/<usage>/ | Tables prêtes : warehouse_fill_rate, daily_sales | Delta | consumption.py (cron nocturne) | Fin de chaîne, lue par l'API et la BI |

Les dates (`ingest_date`, `process_date`, `dim_date`) sont des jours du fuseau `TZ` du `.env` (session Spark
et conteneurs `cron`, `lake-batch`, `lake-ingest`) : « hier » pour le cron est la même journée que la partition.

Planning (`data/cron/ofelia.ini`, heure locale) : extract_reference 00:30, staging orders 00:45,
inventory 00:50, payments 00:55, shipments 01:00, curated 01:10, consumption 01:40, maintenance 03:30,
catalog_refresh 04:00 (page `docs/lake/out/catalog.html`).

Maintenance (`data/lakehouse/jobs/maintenance.py`, 03:30) : `OPTIMIZE` puis `VACUUM` 168 h sur **toutes** les tables Delta des
cinq zones (raw des 8 topics de `raw_ingest.py`, dont catalog, audit et alerts ; staging et quarantine des 4 entités,
plus quarantine/dim_products ; les 7 tables curated ; les 2 tables consumption). Le time travel est donc possible
sur 7 jours dans chaque zone. `data/lakehouse/tests/test_maintenance.py` vérifie que chaque table de `data/lakehouse/conf/catalog.yaml`
est couverte.

Pas encore fait : ventes par marque (jointure fact_order_lines x dim_products) et bilan Black Friday en
zone consumption, job de rejeu de la quarantaine.

Time travel : `SELECT * FROM delta.\`s3a://watchstore-lake/curated/fact_stock_snapshots\` VERSION AS OF 12`
et `RESTORE TABLE ... TO VERSION AS OF 12` (démonstration de soutenance).
