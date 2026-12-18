# data/databases/postgres/migrations

## 1. Présentation et rôle

Les fichiers de [`../sql/`](../sql/README.md) ne s'exécutent qu'à la création de la base. Ce dossier contient les
évolutions à appliquer **à une base déjà initialisée**, sans effacer les données. Chaque migration est idempotente
(rejouable sans erreur) et reproduit ce que contient déjà `sql/` pour une base neuve. Rien ne les exécute
automatiquement : elles sont lancées à la main, en superutilisateur.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  DEV["développeur"] -->|"docker compose exec -T postgres psql < fichier"| PG[("base existante")]
  SQL["sql/ (base neuve)"] -. même contenu .- MIG["migrations/ (base existante)"]
  PG --> O["services/orders-service (idempotence)"]
  PG --> CR["cron (partitions, purge)"]
  PG --> BK["make backup-check (backup_ro)"]
  PG --> PAY["services/payment-service<br/>(colonnes fraude / Stripe)"]
  PG --> FL["Spark fraud_detection<br/>(types d'alerte fraud_*)"]
  PG --> SH["services/shop-service<br/>(schéma shop)"]
```

## 3. Structure détaillée

```
data/databases/postgres/migrations/
├── 2026-10-29_maintenance.sql
├── 2026-10-29_orders_idempotency.sql
├── 2026-11-03_shop_fraude.sql
├── 2026-11-05_backup_ro_audit.sql
├── 2026-11-05_inventory_stock_version.sql
├── 2026-12-04_assistant.sql
├── 2026-12-05_auth_courier.sql
├── 2026-12-05_deliveries.sql
└── 2026-12-05_shop_card_failures.sql
```

| Fichier | Équivalent pour une base neuve | Effet |
|---|---|---|
| `2026-10-29_maintenance.sql` | `sql/10_maintenance.sql` + droits sur les séquences de `init/00_roles_and_schemas.sh` | crée ou remplace `orders.create_future_partitions` et les trois `purge_outbox` ; `GRANT SELECT ON ALL SEQUENCES` des schémas orders, inventory, payments, auth à `backup_ro` (sinon `pg_dump` échoue) |
| `2026-10-29_orders_idempotency.sql` | colonne et index de `sql/01_orders.sql` | `idempotency_keys.response_body jsonb`, index `idx_idem_order` ; fige le corps des réponses des commandes déjà finalisées (forme de `repository.load_order`) ou un corps d'erreur générique (409 / 503) |
| `2026-11-03_shop_fraude.sql` | colonnes de `sql/03_payments.sql`, contrainte et index de `sql/05_analytics.sql`, tout `sql/11_shop.sql` | `payments.payments` : `customer_id`, `card_fingerprint`, `provider` (défaut `simulation`), `provider_ref`, index `idx_payments_customer` ; `analytics.alerts` : contrainte `alerts_alert_type_check` supprimée puis recréée avec les quatre `fraud_*`, index `idx_alerts_subject` ; schéma `shop` : `accounts`, `sessions`, `idx_sessions_expiry`. **Prérequis** : `make db-add-schema NAME=shop` (rôle `svc_shop`, `SHOP_DB_PWD` dans `.env`) |
| `2026-11-05_backup_ro_audit.sql` | droit de `sql/09_audit.sql` | `GRANT SELECT ON SEQUENCE audit.events_id_seq TO backup_ro` : `make backup-check` sauvegarde le schéma `audit` sans erreur de droits sur une base existante |
| `2026-12-04_assistant.sql` | `sql/12_assistant.sql` | extension `vector` et table `assistant.chunks` (après `make db-add-schema NAME=assistant`) |
| `2026-12-05_auth_courier.sql` | rôle `courier` de `sql/04_auth.sql` | contrainte `roles_name_check` élargie, rôle livreur inséré |
| `2026-12-05_deliveries.sql` | `sql/13_deliveries.sql` | adresse de livraison sur `orders`, tables `couriers` et `deliveries` |
| `2026-12-05_shop_card_failures.sql` | `card_failures` de `sql/11_shop.sql` | refus de paiement par empreinte de carte |
| `2026-11-05_inventory_stock_version.sql` | vue `stock_available` de `sql/02_inventory.sql` | `CREATE OR REPLACE VIEW inventory.stock_available` avec la colonne `version` en dernière position (droits conservés) : `GET /v1/inventory/{id}` et `/low-stock` renvoient `version`, comme le schéma `StockLevel` du contrat |

## 4. Fonctionnement technique et fonctionnel

- Convention de nommage : `AAAA-MM-JJ_<sujet>.sql` ; l'ordre chronologique est l'ordre d'application.
- Idempotence : `CREATE OR REPLACE FUNCTION`, `CREATE OR REPLACE VIEW` (colonnes ajoutées seulement en fin de liste), `ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`,
  `CREATE TABLE IF NOT EXISTS`, `DROP CONSTRAINT IF EXISTS` puis `ADD CONSTRAINT`, `UPDATE` limités aux lignes où
  `response_body IS NULL`.
- Propriété : `SET ROLE svc_<nom>` avant de créer, pour que les objets appartiennent au service comme à l'init.
- Il n'y a pas de table de suivi des migrations appliquées.

## 5. Flux de données et interactions

Entrée : la base en place. Sorties : fonctions appelées par `data/cron/ofelia.ini`, colonne lue et écrite par
`services/orders-service/app/repository.py` (rejeu d'un `POST /v1/orders` avec la même clé d'idempotence), droits utilisés
par `tools/backup/backup_restore.sh` ; colonnes écrites par `services/payment-service` (`INSERT` de `customer_id`,
`card_fingerprint`, `provider`, `provider_ref`), types d'alerte acceptés pour `FraudDetectionJob`, tables du
service `shop` ; colonne `version` de la vue lue par `services/stock-service` (`SELECT * FROM stock_available`).

## 6. Démarrage et exécution

```bash
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < data/databases/postgres/migrations/2026-10-29_maintenance.sql
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < data/databases/postgres/migrations/2026-10-29_orders_idempotency.sql
make db-add-schema NAME=shop       # une seule fois : rôle svc_shop et schéma shop
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < data/databases/postgres/migrations/2026-11-03_shop_fraude.sql
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < data/databases/postgres/migrations/2026-11-05_backup_ro_audit.sql
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < data/databases/postgres/migrations/2026-11-05_inventory_stock_version.sql
```

Prérequis : conteneur `postgres` démarré. Inutile après un `make reset` (la base neuve a déjà tout). Appliquer
`2026-11-03_shop_fraude.sql` **avant** de démarrer les nouvelles versions de payments, de shop et de spark-streaming : sans
elle, l'`INSERT` de payments échoue (colonnes absentes) et le sink JDBC de `FraudDetectionJob` est rejeté par le
`CHECK` de `alert_type`.

## 7. Exemples pratiques

```bash
# Vérifier que la migration d'idempotence est passée
docker compose exec postgres psql -U postgres -d watchstore -c '\d orders.idempotency_keys'
# ... response_body | jsonb ...

# Vérifier les fonctions de maintenance
docker compose exec postgres psql -U postgres -d watchstore -c '\df orders.*'

# Vérifier la migration boutique / fraude
docker compose exec postgres psql -U postgres -d watchstore -c '\d payments.payments' -c '\dt shop.*'
# ... customer_id | uuid ... provider | text | not null default 'simulation'::text ...
# shop | accounts | table | svc_shop   /   shop | sessions | table | svc_shop

# Vérifier la vue du stock (dernière colonne : version)
docker compose exec postgres psql -U postgres -d watchstore -c '\d inventory.stock_available'
```

## 8. Guide de navigation et de maintenance

- Toute modification d'un fichier de `sql/` sur une base qui existe ailleurs doit avoir sa migration ici, avec le
  même contenu, idempotente.
- Rejouer une migration déjà appliquée ne doit rien casser : tester deux fois de suite.
- Logs : la sortie de `psql` s'affiche dans le terminal ; erreurs fréquentes : `role "svc_x" does not exist`
  (schéma pas encore créé : `make db-add-schema`), par exemple `svc_shop` pour `2026-11-03_shop_fraude.sql`.
- `make db-add-schema` ne pose pas les droits par défaut de `backup_ro` (contrairement à l'init) : sur une base
  migrée, `backup_ro` ne lit pas `shop.*` sans `GRANT` manuel.

---
Parent : [data/databases/postgres](../README.md)
