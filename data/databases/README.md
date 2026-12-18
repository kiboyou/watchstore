# data/databases/ : bases de données et stockage objet

## 1. Présentation et rôle

Ce dossier déclare le **stockage partagé** de la plateforme, toujours démarré (socle, aucun profil) : PostgreSQL,
MongoDB, Redis, MinIO (fork « Silo ») et deux consoles d'administration. Il contient le fichier Compose de la couche
et la configuration de chaque base : scripts d'initialisation, tables, données de référence.

Règle du découpage : chaque service a ses **données privées**. Dans PostgreSQL, un schéma et un rôle `svc_<nom>` par
service (ADR-003) ; le catalogue a sa base MongoDB. Un service ne lit jamais les tables d'un autre : il appelle son API
ou lit ses événements.

| Sous-dossier | Contenu | README |
|---|---|---|
| `postgres/` | `init/` (rôles et schémas), `sql/` (tables, outbox, CDC, audit, maintenance), `migrations/`, `add-schema.sh` | [postgres/README.md](postgres/README.md) |
| `mongo/` | `init/` (replica set, utilisateurs, validateur, index), `seed/` (34 montres d'exemple) | [mongo/README.md](mongo/README.md) |
| `minio/` | `init.sh` : création des buckets, versionnage des sauvegardes | [minio/README.md](minio/README.md) |
| `pgadmin/` | `servers.json` : serveur « WatchStore » pré-déclaré | [pgadmin/README.md](pgadmin/README.md) |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ORD["orders"] & INV["inventory"] & PAY["payments"] & AUTH["auth"] & SHOP["shop"] -->|"SQL, un schéma chacun"| PG[("postgres")]
  DASH["dashboard"] -->|"lecture analytics"| PG
  LOGS["logs"] -->|"audit (SELECT, INSERT)"| PG
  SS["spark-streaming"] -->|"upsert analytics"| PG
  CAT["catalog"] --> MG[("mongo<br/>catalog.products")]
  CAT & AUTH --> RD[("redis")]
  CAT -->|"images"| MI[("minio")]
  SS -->|"checkpoints"| MI
  LAKE["lakehouse"] -->|"Delta"| MI
  PG -->|"WAL logique"| KC["Debezium (data/kafka)"]
  MG -->|"change stream"| KC
  PGA["pgadmin"] --> PG
  ME["mongo-express"] --> MG
```

## 3. Structure détaillée

```
data/databases/
├── README.md
├── compose.yaml      postgres, mongo, redis, minio, minio-init, pgadmin, mongo-express (socle)
├── postgres/         init/, sql/ (+ sql/cron/), migrations/, add-schema.sh
├── mongo/            init/, seed/
├── minio/            init.sh
└── pgadmin/          servers.json
```

| Conteneur | Image | Port hôte | Montage |
|---|---|---|---|
| `postgres` | `postgres:${POSTGRES_VERSION}` | 5432 (`POSTGRES_PORT`) | `postgres/init` vers `/docker-entrypoint-initdb.d:ro`, `postgres/sql` vers `/sql:ro`, volume `pgdata` |
| `mongo` | `mongo:${MONGO_VERSION}` | 27017 (`MONGO_PORT`) | `mongo/init` vers `/docker-entrypoint-initdb.d:ro`, `mongo/seed` vers `/seed:ro`, volume `mongodata` |
| `redis` | `redis:${REDIS_VERSION}` | aucun | aucun (`--save ""`, `--appendonly no`) |
| `minio` (Silo) | `${MINIO_IMAGE}` | 9000 API (`MINIO_API_PORT`), 9001 console (`MINIO_CONSOLE_PORT`) | volume `miniodata` |
| `minio-init` (ponctuel) | `${MINIO_MC_IMAGE}` | aucun | `minio/init.sh` |
| `pgadmin` | `dpage/pgadmin4:${PGADMIN_VERSION}` | 5050 (`PGADMIN_PORT`) | `pgadmin/servers.json`, volume `pgadmindata` |
| `mongo-express` | `mongo-express:${MONGO_EXPRESS_VERSION}` | 8081 (`MONGO_EXPRESS_PORT`) | aucun |

Tous les ports sont publiés sur `${BIND_ADDRESS}` (127.0.0.1).

## 4. Fonctionnement technique et fonctionnel

- **PostgreSQL** démarre avec `wal_level=logical`, `max_replication_slots=8`, `max_wal_senders=8` (Debezium). Le
  script `postgres/init/00_roles_and_schemas.sh` crée un rôle `svc_<nom>` et son schéma pour chaque nom de
  `PG_SERVICE_SCHEMAS`, puis exécute `postgres/sql/` dans l'ordre.
- Le conteneur `postgres` doit recevoir un `<NOM>_DB_PWD` par schéma, sinon l'initialisation d'un volume neuf
  s'arrête (« Mot de passe ... absent du .env »). `make new-service` l'ajoute au-dessus du repère
  `# new-service-pg-env:` de `compose.yaml` : ne pas supprimer ce repère.
- **MongoDB** tourne en replica set `rs0` à un nœud (nécessaire au change stream), avec un keyFile généré à chaque
  démarrage et `--wiredTigerCacheSizeGB 0.25` (sans ce plafond, il prend la moitié de la RAM de la VM). Le
  healthcheck lance `rs.initiate` au premier passage.
- **Redis** ne persiste rien : disjoncteur et jeton de service du catalogue, état volatil d'Auth.
- **MinIO** : `minio-init` crée les buckets de `MINIO_BUCKETS` (`watchstore-lake`, `watchstore-checkpoints`,
  `watchstore-media`, `watchstore-backups`). `watchstore-checkpoints` reçoit les checkpoints de Spark Structured
  Streaming et ceux de l'ingestion du lake.

## 5. Flux de données et interactions

```mermaid
flowchart TB
  W["Écriture métier (service)"] --> T[("table + outbox<br/>même transaction")]
  T -->|"publication watchstore_outbox"| D["Debezium"]
  M[("catalog.products")] -->|"change stream"| D
  D --> K[["Kafka"]]
  K --> S["Spark Structured Streaming"] -->|"upsert"| A[("schéma analytics")]
  CR["cron (Ofelia)"] -->|"docker exec"| P["postgres : sql/cron/*.sql"]
```

Les tâches SQL planifiées (partitions mensuelles, purge des outbox) sont dans `postgres/sql/cron/` et lancées par
le cron du lakehouse (`data/cron/ofelia.ini`).

## 6. Démarrage et exécution

```bash
make up                                  # socle, dont toutes les bases
make db-add-schema NAME=search           # schéma d'un nouveau service sur une base déjà initialisée
make reset                               # efface les volumes : les scripts d'initialisation seront rejoués
```

| Variable | Rôle | Défaut |
|---|---|---|
| `PG_SERVICE_SCHEMAS` | schémas et rôles créés à l'init | `"orders inventory payments auth analytics logs shop"` |
| `<NOM>_DB_PWD`, `BACKUP_DB_PWD`, `CDC_DB_PWD` | mots de passe des rôles PostgreSQL | `CHANGE_ME` (remplacé par `make init`) |
| `MONGO_CATALOG_PWD`, `MONGO_CDC_PWD`, `MONGO_BACKUP_PWD` | utilisateurs MongoDB | `CHANGE_ME` |
| `MINIO_BUCKETS` | buckets créés par `minio-init` | `"watchstore-lake watchstore-checkpoints watchstore-media watchstore-backups"` |
| `TZ` | fuseau | `Europe/Paris` |

## 7. Exemples pratiques

```bash
docker compose exec postgres psql -U postgres -d watchstore -c '\dn+'        # schémas et propriétaires
docker compose exec mongo mongosh --quiet --eval 'rs.status().ok'
docker compose exec postgres psql -U postgres -d watchstore -f /sql/demo_explain.sql
```

| Besoin | Fichier |
|---|---|
| Ajouter une table à un service | `postgres/sql/0X_<service>.sql` + une migration pour les bases existantes |
| Publier les événements d'un nouveau schéma | `postgres/sql/08_publication_cdc.sql` |
| Changer le catalogue d'exemple | `mongo/seed/` |
| Ajouter un bucket | `MINIO_BUCKETS` dans `.env.example` |

## 8. Guide de navigation et de maintenance

- Les scripts d'initialisation (`postgres/init`, `postgres/sql`, `mongo/init`) ne s'exécutent que sur un volume
  **vide**. Après modification : `make reset` puis `make up` (efface les données), ou une migration dans
  `postgres/migrations/`.
- Les README de ces dossiers sont montés dans les conteneurs mais ignorés : chaque outil ne lit que ses extensions
  (`*.sh`, `*.sql`, `*.js`, `*.json`).
- Logs : `make logs s=postgres`, `make logs s=mongo`.
- Le nom des conteneurs `watchstore-postgres-1` est écrit en dur dans `data/cron/ofelia.ini` : changer
  `COMPOSE_PROJECT_NAME` casse les tâches planifiées.

---
Liens : [README parent (data/)](../README.md) · [postgres](postgres/README.md) · [mongo](mongo/README.md) ·
[minio](minio/README.md) · [pgadmin](pgadmin/README.md) · [kafka](../kafka/README.md)
