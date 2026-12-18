# data/databases/postgres

## 1. Présentation et rôle

Tout ce qui crée et fait évoluer la base PostgreSQL unique `watchstore` (`POSTGRES_DB`) : rôles, un schéma par
service, tables, index, partitions, outbox transactionnelles, publication logique pour Debezium, journal d'audit
et fonctions de maintenance appelées par le cron.

Principe (ADR-004, ADR-018, règle 5 du monorepo) : **chaque service a ses données privées**. Le service `orders`
se connecte avec le rôle `svc_orders`, propriétaire du schéma `orders` et de lui seul ; il ne peut pas lire
`inventory`. Les liens entre services (`product_id`, `reservation_id`, `payment_id`) sont vérifiés par le code,
jamais par des clés étrangères.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph PG["conteneur postgres (data/databases/compose.yaml)"]
    I["init/00_roles_and_schemas.sh"] -->|"exécute /sql/[0-9]*.sql"| S["sql/"]
    C["sql/cron/"]
  end
  O["services/orders-service<br/>svc_orders"] -->|SQL| PG
  IN["services/stock-service<br/>svc_inventory"] -->|SQL| PG
  PA["services/payment-service<br/>svc_payments"] -->|SQL| PG
  AU["services/auth-service<br/>svc_auth"] -->|SQL| PG
  FL["Spark Structured Streaming<br/>svc_analytics"] -->|"JDBC upsert"| PG
  DA["data/dashboard-api<br/>svc_analytics"] -->|SQL| PG
  LG["services/logs-service<br/>svc_logs"] -->|"INSERT audit.events"| PG
  SH["services/shop-service<br/>svc_shop"] -->|"SQL (comptes, sessions)"| PG
  PG -->|"WAL logique, publication watchstore_outbox<br/>svc_cdc"| DZ["Debezium (kafka-connect)"]
  CR["cron Ofelia"] -->|"docker exec psql -f /sql/cron/*.sql"| C
  BK["backup_ro : Grafana, lake, générateur, backup"] -->|"SELECT"| PG
  MK["make db-add-schema"] --> AS["add-schema.sh"] -->|"docker compose exec psql"| PG
```

Montages (`data/databases/compose.yaml`) : `data/databases/postgres/init` → `/docker-entrypoint-initdb.d:ro`,
`data/databases/postgres/sql` → `/sql:ro`, volume `pgdata`. Commande : `postgres -c wal_level=logical
-c max_replication_slots=8 -c max_wal_senders=8` (indispensable à Debezium). Port hôte `POSTGRES_PORT` (5432).

## 3. Structure détaillée

```
data/databases/postgres/
├── add-schema.sh                      schéma + rôle d'un nouveau service sur une base existante
├── init/
│   └── 00_roles_and_schemas.sh        POINT D'ENTRÉE de l'initialisation (volume vide)
├── sql/                               exécutés dans l'ordre par le script d'init
│   ├── 01_orders.sql                  schéma orders (partitionné) + outbox
│   ├── 02_inventory.sql               schéma inventory + outbox + reserve_line()
│   ├── 03_payments.sql                schéma payments (client, empreinte carte, prestataire) + outbox
│   ├── 04_auth.sql                    schéma auth + 5 rôles applicatifs
│   ├── 05_analytics.sql               résultats du temps réel (KPI, alertes dont fraude, remplissage)
│   ├── 07_seed_reference.sql          entrepôts + stock initial des 34 montres
│   ├── 08_publication_cdc.sql         publication logique watchstore_outbox
│   ├── 09_audit.sql                   schéma audit (journal chaîné)
│   ├── 10_maintenance.sql             fonctions de partitions et de purge
│   ├── 11_shop.sql                    schéma shop : comptes clients et sessions de la boutique
│   ├── demo_explain.sql               démonstration EXPLAIN (jamais exécuté à l'init)
│   └── cron/                          SQL des jobs nocturnes (jamais exécuté à l'init)
└── migrations/                        mêmes évolutions pour une base DÉJÀ initialisée
```

| Fichier / dossier | Rôle |
|---|---|
| [init/](init/README.md) | script générique de rôles et schémas, puis exécution de `sql/` |
| [sql/](sql/README.md) | DDL de chaque service, données de référence, CDC, audit, maintenance |
| [sql/cron/](sql/cron/README.md) | appels des fonctions de maintenance par Ofelia |
| [migrations/](migrations/README.md) | scripts idempotents pour une base existante |
| `add-schema.sh` | `make db-add-schema NAME=<nom>` : rôle `svc_<nom>` + schéma `<nom>` sans réinitialiser, avec la lecture seule de `backup_ro` (USAGE et droits par défaut, comme l'init) |

## 4. Fonctionnement technique et fonctionnel

### Ordre d'exécution à l'initialisation (volume `pgdata` vide)

1. L'image `postgres` crée la base `POSTGRES_DB` et le superutilisateur `POSTGRES_USER`.
2. Elle exécute `/docker-entrypoint-initdb.d/00_roles_and_schemas.sh` :
   1. `REVOKE ALL ON SCHEMA public FROM PUBLIC`, `CREATE EXTENSION pgcrypto` (`gen_random_uuid()`) ;
   2. pour chaque nom de `PG_SERVICE_SCHEMAS` : rôle `svc_<nom>` (mot de passe `<NOM>_DB_PWD`), schéma `<nom>`
      lui appartenant, `search_path` du rôle = `<nom>` ;
   3. rôles transverses `backup_ro` (LOGIN) et `svc_cdc` (LOGIN REPLICATION) ;
   4. droits par défaut : `SELECT` sur les tables et séquences futures de chaque schéma pour `backup_ro` ;
   5. `/sql/[0-9]*.sql` dans l'ordre lexical : 01, 02, 03, 04, 05, 07, 08, 09, 10, 11 (il n'y a pas de 06).
3. Les fichiers 01 à 05, 07 et 11 font `SET ROLE svc_<nom>` : les objets appartiennent au rôle du service. 08 et 09
   tournent en superutilisateur ; 10 change de rôle pour chaque fonction.

### Rôles

| Rôle | Créé par | Droits | Utilisé par |
|---|---|---|---|
| `postgres` (`POSTGRES_USER`) | image | superutilisateur | init, cron, migrations, pgAdmin, `make backup-check` (restauration) |
| `svc_orders` | init | propriétaire du schéma `orders` | `services/orders-service` |
| `svc_inventory` | init | propriétaire de `inventory` | `services/stock-service` |
| `svc_payments` | init | propriétaire de `payments` | `services/payment-service` |
| `svc_auth` | init | propriétaire de `auth` | `services/auth-service`, `seed-auth` |
| `svc_analytics` | init | propriétaire de `analytics` | Spark Structured Streaming (écriture), `data/dashboard-api` (lecture) |
| `svc_logs` | init | propriétaire de `logs` (vide) ; `SELECT, INSERT` sur `audit.events` | `services/logs-service` |
| `svc_shop` | init (ou `make db-add-schema NAME=shop` sur une base existante) | propriétaire de `shop` | `services/shop-service` |
| `backup_ro` | init | `USAGE` + `SELECT` sur les tables et séquences de chaque schéma de service, `SELECT` sur `audit.events` | `tools/backup` (pg_dump), Grafana (source `pg-analytics`), lake (`extract_reference.py`), générateur de trafic |
| `svc_cdc` | init | `REPLICATION`, `USAGE` sur `orders`, `inventory`, `payments`, `SELECT` sur leurs `outbox` | Debezium |

### Schémas et tables

| Schéma | Tables (et autres objets) | Fichier |
|---|---|---|
| `orders` | `customers`, `orders` (partitionnée), `order_lines` (partitionnée), `order_status_history`, `idempotency_keys`, `outbox` ; type `order_status` ; séquence `order_ref_seq` | `sql/01_orders.sql` |
| `inventory` | `warehouses`, `stock_levels`, `reservations`, `reservation_lines`, `stock_movements`, `outbox` ; vue `stock_available` ; fonction `reserve_line()` | `sql/02_inventory.sql` |
| `payments` | `payments` (dont `customer_id`, `card_fingerprint`, `provider`, `provider_ref`), `outbox` | `sql/03_payments.sql` |
| `auth` | `users`, `roles`, `user_roles`, `service_clients`, `refresh_tokens`, `access_denials` | `sql/04_auth.sql` |
| `analytics` | `kpi_windows`, `alerts` (9 types, dont 4 `fraud_*` par client), `warehouse_fill` | `sql/05_analytics.sql` |
| `logs` | aucune table (schéma créé par la liste `PG_SERVICE_SCHEMAS`) | — |
| `audit` | `events` (appartient à `postgres`) | `sql/09_audit.sql` |
| `shop` | `accounts` (comptes clients facultatifs, scrypt), `sessions` (empreinte SHA-256 du jeton) ; pas d'outbox | `sql/11_shop.sql` |

### Outbox et publication CDC

Chaque schéma `orders`, `inventory`, `payments` a une table `outbox(event_id, aggregate_type, aggregate_id,
event_type, payload jsonb, created_at)`. Le service y écrit l'événement **dans la même transaction** que la donnée
métier. La publication `watchstore_outbox` (`08_publication_cdc.sql`) couvre les trois tables ; Debezium s'y
abonne avec le slot `watchstore_outbox_slot` (créé par Debezium), puis l'`EventRouter` route chaque ligne vers
`watchstore.<aggregate_type>.v1` avec `aggregate_id` comme clé (voir
[kafka-connect/connectors](../../kafka/connect/connectors/README.md)). `aggregate_type` vaut par défaut le nom du
schéma ; `orders` écrit aussi `shipments` (topic `watchstore.shipments.v1`).

### Partitions et maintenance

- `orders.orders` et `orders.order_lines` sont partitionnées par mois (`created_at`, `order_created_at`). L'init
  crée 16 partitions (de 12 mois en arrière à 3 mois en avance) et une partition `DEFAULT` chacune.
- `orders.create_future_partitions(n)` (`sql/10_maintenance.sql`), appelée chaque nuit à 00:10, crée les mois
  manquants jusqu'à `n` mois d'avance. Si la partition `DEFAULT` contient déjà des lignes du mois, elle **ne crée
  rien** et lève un `WARNING` (déplacer les lignes supprimerait les lignes de commande en cascade).
- `<schéma>.purge_outbox(interval)` (04:30) supprime les lignes outbox de plus de 7 jours, seulement si le slot
  `watchstore_outbox_slot` existe (sinon Debezium n'aurait pas encore lu ces lignes).
- Les fonctions sont `SECURITY DEFINER`, propriété du rôle du schéma, `EXECUTE` retiré à `PUBLIC`.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant S as services/orders-service (svc_orders)
  participant DB as PostgreSQL
  participant D as Debezium (svc_cdc)
  participant K as Kafka
  participant C as cron (postgres)
  S->>DB: BEGIN ; INSERT orders, order_lines ; INSERT outbox ; COMMIT
  DB-->>D: WAL logique (publication watchstore_outbox)
  D->>K: watchstore.orders.v1 (clé aggregate_id, valeur payload)
  Note over C,DB: chaque nuit
  C->>DB: SELECT orders.create_future_partitions(3)
  C->>DB: SELECT <schéma>.purge_outbox()
```

## 6. Démarrage et exécution

| Variable | Rôle | Défaut (`.env.example`) |
|---|---|---|
| `POSTGRES_DB` | nom de la base | `watchstore` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` | superutilisateur | `postgres` / `CHANGE_ME` |
| `PG_SERVICE_SCHEMAS` | schémas et rôles `svc_<nom>` | `"orders inventory payments auth analytics logs shop"` |
| `ORDERS_DB_PWD` ... `LOGS_DB_PWD`, `SHOP_DB_PWD` | mot de passe de chaque `svc_<nom>` | `CHANGE_ME` |
| `BACKUP_DB_PWD` | mot de passe de `backup_ro` | `CHANGE_ME` |
| `CDC_DB_PWD` | mot de passe de `svc_cdc` (aussi dans `secrets/connect.properties`) | `CHANGE_ME` |
| `POSTGRES_PORT` | port hôte | `5432` |
| `TZ` | fuseau du serveur (cron) | `Europe/Paris` |

```bash
make up                              # démarre postgres et exécute l'init si le volume est vide
make reset && make up                # rejoue toute l'initialisation (EFFACE les données)
make db-add-schema NAME=search       # nouveau schéma sur une base existante
# Base créée avant la boutique et la détection de fraude :
make db-add-schema NAME=shop && docker compose exec -T postgres sh -c \
  'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < data/databases/postgres/migrations/2026-11-03_shop_fraude.sql
```

## 7. Exemples pratiques

```bash
# Se connecter en superutilisateur
docker compose exec postgres psql -U postgres -d watchstore

# Tables d'un schéma
docker compose exec postgres psql -U postgres -d watchstore -c '\dt orders.*'

# Le cloisonnement fonctionne : svc_orders ne lit pas inventory
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SET ROLE svc_orders; SELECT * FROM inventory.stock_levels LIMIT 1"
# => ERROR:  permission denied for schema inventory

# Événements en attente dans l'outbox
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT event_type, count(*) FROM orders.outbox GROUP BY 1"

# Slot Debezium (profil stream)
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT slot_name, active, confirmed_flush_lsn FROM pg_replication_slots"

# Partitions
docker compose exec postgres psql -U postgres -d watchstore -c "SELECT * FROM orders.create_future_partitions(3)"

# Paiements par prestataire et cartes distinctes par client (entrées de la détection de fraude)
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT provider, status, count(*), count(DISTINCT card_fingerprint) FROM payments.payments GROUP BY 1, 2"
```

Avec pgAdmin : http://localhost:5050, serveur « WatchStore » déjà déclaré (voir [pgadmin](../pgadmin/README.md)).

## 8. Guide de navigation et de maintenance

| Besoin | À modifier |
|---|---|
| Nouvelle table d'un service existant | `sql/0X_<service>.sql` (base neuve) **et** un fichier de `migrations/` (bases existantes) |
| Nouveau service avec base | `make new-service ... ` (ajoute le nom à `PG_SERVICE_SCHEMAS` et le mot de passe), puis `make db-add-schema NAME=<nom>` si la base existe |
| Publier les événements d'un nouveau schéma | table `outbox` + `GRANT ... TO svc_cdc` dans son fichier, `08_publication_cdc.sql`, `table.include.list` du connecteur |
| Changer la rétention des outbox | défaut `p_keep` de `purge_outbox` (`10_maintenance.sql`) ou l'appel dans `sql/cron/purge_outbox.sql` |
| Index | dans le fichier du service ; mesurer avec `sql/demo_explain.sql` |

Pièges :

- Les scripts d'init ne tournent que sur un volume **vide** ; un `.sql` modifié n'a aucun effet sur une base
  existante (`make reset` ou migration).
- `add-schema.sh` pose les mêmes droits que l'init pour `backup_ro` (`GRANT USAGE` et `ALTER DEFAULT PRIVILEGES`
  sur les tables et séquences futures de `svc_<nom>`) : la sauvegarde et Grafana voient le nouveau schéma. Il ne crée
  pas les tables (fichier de `migrations/`).
- Un mot de passe `<NOM>_DB_PWD` manquant arrête l'init (« Mot de passe ... absent du .env »). Un `.env` antérieur à
  la boutique n'a ni `shop` dans `PG_SERVICE_SCHEMAS` ni `SHOP_DB_PWD` : l'init échoue alors sur `11_shop.sql`
  (`SET ROLE svc_shop`). `make init` ajoute désormais `SHOP_DB_PWD` à un `.env` existant et signale le nom `shop`
  manquant dans `PG_SERVICE_SCHEMAS` (à ajouter à la main). Chaque `<NOM>_DB_PWD` doit aussi figurer dans
  l'environnement du conteneur `postgres` (`data/databases/compose.yaml`, repère `# new-service-pg-env:`, complété par
  `make new-service`) : voir [init](init/README.md), section 8.
- Logs : `docker compose logs postgres` (la sortie de l'init y apparaît : `>> /sql/01_orders.sql`, `schéma ... créés`).

**Responsable** : P1 (voir `docs/planning/`).

---
Parent : [infra](../README.md) · Sous-dossiers : [init](init/README.md) · [sql](sql/README.md) ·
[sql/cron](sql/cron/README.md) · [migrations](migrations/README.md)
