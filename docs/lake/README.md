# docs/lake/ : documentation du lakehouse

## 1. Présentation et rôle

Ce dossier documente l'**organisation du data lake** (Delta Lake sur MinIO, bucket `watchstore-lake`) : les cinq zones
(raw, staging, quarantine, curated, consumption), leurs chemins, ce qui les écrit, les règles de passage d'une zone à
l'autre, le planning nocturne et la démonstration de time travel. Il reçoit aussi, à l'exécution, la page HTML du
catalogue de données générée par le job `catalog_refresh.py`.

Le code est dans `data/lakehouse/` (jobs PySpark) ; ce dossier explique le modèle, `data/lakehouse/README.md` explique le code.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  Z["docs/lake/zones.md"] -->|"décrit"| LAKE["data/lakehouse/jobs/*.py<br/>(PySpark + Delta)"]
  LAKE -->|"lit/écrit s3a://watchstore-lake"| MINIO[("MinIO")]
  CRON["data/cron/ofelia.ini"] -->|"planifie"| LAKE
  LB["conteneur lake-batch<br/>catalog_refresh.py"] -->|"volume ./docs/lake/out<br/>→ /opt/lake/out"| OUT["docs/lake/out/catalog.html"]
```

- **Entrant** : `lake-batch` monte `./docs/lake/out` sur `/opt/lake/out` (`data/lakehouse/compose.yaml`) ;
  `data/lakehouse/jobs/catalog_refresh.py` y écrit `catalog.html`.
- **Sortant** : renvoie vers `data/lakehouse/jobs/`, `data/cron/ofelia.ini`, ADR-005 (Delta), ADR-006 (catalogue de données),
  ADR-014 (cron).

## 3. Structure détaillée

```
docs/lake/
├── README.md
├── zones.md
└── out/               créé à l'exécution (non versionné) : catalog.html
```

| Fichier | Rôle | Quand le lire |
|---|---|---|
| `zones.md` | Tableau des zones (chemin, contenu, format, job qui écrit, règle de passage), fuseau des dates, planning des jobs, ce qui n'est pas encore fait, commandes de time travel | Avant de modifier un job du lake ou de lire une table Delta |
| `out/catalog.html` | Page du catalogue de données (tables, colonnes) **générée** par `catalog_refresh.py` à 04:00 | Pour parcourir les tables du lake sans Spark |

## 4. Fonctionnement technique et fonctionnel

Résumé de `zones.md` :

| Zone | Écrit par | Règle principale |
|---|---|---|
| raw | `raw_ingest.py` (continu, micro-lot chaque minute) | messages Kafka tels quels + offset, partition, `ingested_at` ; append-only |
| staging | `staging.py` (nuit) | typage, dédoublonnage sur `event_id`, `customer_id` remplacé par un HMAC-SHA256 (`PII_HASH_SECRET`) |
| quarantine | `staging.py`, `extract_reference.py` | lignes rejetées + `_violations` + `rejected_at` ; rejeu manuel |
| curated | `curated.py`, `extract_reference.py` | faits et dimensions (`fact_orders`, `fact_order_lines`, `fact_stock_snapshots`, `fact_shipments`, `dim_products`, `dim_warehouses`, `dim_date`) |
| consumption | `consumption.py` (nuit) | `warehouse_fill_rate`, `daily_sales` |

Les dates (`ingest_date`, `process_date`) suivent le fuseau `TZ` du `.env`.

## 5. Flux de données et interactions

```mermaid
flowchart LR
  K[["Kafka"]] --> RAW["raw"] --> STG["staging"]
  STG -->|"règle bloquante KO"| Q["quarantine"]
  STG --> CUR["curated"] --> CON["consumption"]
  PG[("PostgreSQL / MongoDB")] -->|"extract_reference 00:30"| CUR
```

Planning (heure locale, `data/cron/ofelia.ini`) : extract_reference 00:30, staging orders 00:45, inventory 00:50,
payments 00:55, shipments 01:00, curated 01:10, consumption 01:40, maintenance 03:30 (OPTIMIZE + VACUUM 168 h sur
toutes les tables Delta des cinq zones), catalog_refresh 04:00.

## 6. Démarrage et exécution

Profils `stream` et `lake` : `make up-lake` (ou `make up-all`).

| Variable | Rôle | Défaut |
|---|---|---|
| `TZ` | Fuseau des dates de partition et des horaires du cron | `Europe/Paris` |
| `PII_HASH_SECRET` | Clé du HMAC de pseudonymisation en staging | `CHANGE_ME` (remplacé par `make init`) |
| `MINIO_BUCKETS` | Buckets créés au démarrage, dont `watchstore-lake` | `watchstore-lake watchstore-checkpoints watchstore-media watchstore-backups` |

## 7. Exemples pratiques

```bash
make lake-job j="staging.py orders --date 2026-11-02"   # rejouer une journée de staging
make lake-job j="catalog_refresh.py"                    # régénérer docs/lake/out/catalog.html
make restore-lake VERSION=12                            # historique puis RESTORE de curated/fact_stock_snapshots
docker compose logs cron                                # voir les passages nocturnes
```

Time travel (dans `lake-batch`) : `SELECT * FROM delta.\`s3a://watchstore-lake/curated/fact_stock_snapshots\` VERSION AS OF 12`.

## 8. Guide de navigation et de maintenance

- **Nouvelle table ou nouvelle zone** : modifier le job dans `data/lakehouse/jobs/`, l'ajouter à `TABLES` de `data/lakehouse/jobs/maintenance.py`
  (listes `CURATED` / `CONSUMPTION` ; les topics raw et les entités staging sont repris automatiquement), puis la ligne
  correspondante de `zones.md`.
- **Nouvel horaire** : `data/cron/ofelia.ini`, puis le paragraphe « Planning » de `zones.md`.
- **Logs** : `docker compose logs cron`, `docker compose logs lake-batch`, `docker compose logs lake-ingest` ; métriques
  des jobs dans la Pushgateway (alerte `BatchJobNotSucceeded`).
- `docs/lake/out/` est ignoré par git (`.gitignore`) : le `catalog.html` produit par `catalog_refresh` n'apparaît pas
  dans `git status`.

---
Liens : [README parent](../README.md)
