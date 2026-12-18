# data/databases/postgres/sql

## 1. Présentation et rôle

Le DDL de la base : tables de chaque service, données de référence, publication logique pour Debezium, journal
d'audit et fonctions de maintenance. Monté sur `/sql` dans le conteneur `postgres` ; les fichiers numérotés
(`/sql/[0-9]*.sql`) sont exécutés dans l'ordre par [`../init/00_roles_and_schemas.sh`](../init/README.md), **une
seule fois**, sur un volume vide. `demo_explain.sql` et [`cron/`](cron/README.md) ne sont jamais exécutés à l'init.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  INIT["init/00_roles_and_schemas.sh"] -->|"psql -f, ordre lexical"| F["01 ... 11"]
  F --> O[("orders")] & I[("inventory")] & P[("payments")] & A[("auth")] & AN[("analytics")] & AU[("audit")] & SH[("shop")]
  O & I & P -->|"outbox → publication watchstore_outbox"| DZ["Debezium"]
  CR["cron/ (Ofelia)"] -->|"appelle les fonctions de 10_maintenance.sql"| O & I & P
  SVC["services/*"] -->|"SQL avec svc_<nom>"| O & I & P & A & AN & SH
  FL["Spark Structured Streaming"] -->|"upsert svc_analytics"| AN
  LG["services/logs-service"] -->|"INSERT"| AU
```

## 3. Structure détaillée

```
data/databases/postgres/sql/
├── 01_orders.sql
├── 02_inventory.sql
├── 03_payments.sql
├── 04_auth.sql
├── 05_analytics.sql
├── 07_seed_reference.sql
├── 08_publication_cdc.sql
├── 09_audit.sql
├── 10_maintenance.sql
├── 11_shop.sql
├── 12_assistant.sql
├── 13_deliveries.sql
├── demo_explain.sql
└── cron/
    ├── create_partitions.sql
    └── purge_outbox.sql
```

| Fichier | Exécuté en | Contenu |
|---|---|---|
| `01_orders.sql` | `svc_orders` | type `order_status` (pending, paid, preparing, shipped, delivered, payment_failed, cancelled) ; `customers` ; séquence `order_ref_seq` (référence `WS-AAAA-NNNNNN`) ; `orders` et `order_lines` partitionnées par mois (PK incluant la clé de partition, `line_total_cents` calculée, quantité 1 à 10) ; `order_status_history` ; `idempotency_keys` (`response_body` NULL = en cours) ; `outbox` ; 16 partitions mensuelles + `DEFAULT` ; index |
| `02_inventory.sql` | `svc_inventory` | types `warehouse_kind`, `reservation_status`, `movement_reason` ; `warehouses` (id `WH-XXX`, capacité, seuil d'alerte 90 %) ; `stock_levels` (`reserved <= on_hand`, verrou optimiste `version`) ; vue `stock_available` (`available = on_hand - reserved`, avec `version` ; base existante : `migrations/2026-11-05_inventory_stock_version.sql`) ; `reservations` (expiration 15 min, `idem_key` unique) ; `reservation_lines` ; `stock_movements` ; `outbox` (clé = `warehouse_id`) ; fonction `reserve_line(produit, entrepôt, qté)` qui lève `INSUFFICIENT_STOCK` |
| `03_payments.sql` | `svc_payments` | type `payment_status` ; `payments` (`idem_key` unique, `method` card/paypal/transfer, `card_last4` seulement, motif obligatoire si `refused`, `customer_id` et `card_fingerprint` pour la détection de fraude, `provider` `simulation`/`stripe` et `provider_ref` = id du PaymentIntent) ; index `idx_payments_customer (customer_id, created_at)` ; `outbox` |
| `04_auth.sql` | `svc_auth` | `users` (bcrypt `$2a/$2b/$2y`), `roles` (admin, catalog_manager, analyst, logistics, courier, service_account, insérés ici), `user_roles`, `service_clients` (clé d'API hachée, scopes), `refresh_tokens`, `access_denials` (401/403) |
| `05_analytics.sql` | `svc_analytics` | `kpi_windows` (PK `window_start, metric`), `alerts` (id déterministe, 9 types dont les 4 `fraud_*`, 3 sévérités, index `idx_alerts_subject (subject_id, detected_at DESC)`), `warehouse_fill` (PK `warehouse_id, window_start`) |
| `07_seed_reference.sql` | `svc_inventory` | entrepôts WH-REI (Reims, 5000), WH-PAR (Paris, 400), WH-LYO (Lyon, 300) ; stock initial des montres WS-000001 à WS-000034 |
| `08_publication_cdc.sql` | superutilisateur | `CREATE PUBLICATION watchstore_outbox FOR TABLE orders.outbox, inventory.outbox, payments.outbox` |
| `09_audit.sql` | superutilisateur | schéma `audit` (propriétaire `postgres`), `audit.events` (`source_key` unique, `prev_hash`, `hash`), droits `SELECT, INSERT` pour `svc_logs`, `SELECT` pour `backup_ro` (table et séquence `events_id_seq`, lue par `pg_dump`) |
| `10_maintenance.sql` | `svc_orders`, `svc_inventory`, `svc_payments` | `orders.create_future_partitions(int)`, `orders/inventory/payments.purge_outbox(interval)` |
| `11_shop.sql` | `svc_shop` | `accounts` (comptes clients facultatifs de la boutique : e-mail unique en minuscules, mot de passe haché scrypt), `sessions` (empreinte SHA-256 du jeton de cookie, expiration, `ON DELETE CASCADE`), index `idx_sessions_expiry` ; `card_failures` (empreinte de carte refusée et date : 3 refus en 30 min bloquent la carte) ; `IF NOT EXISTS` (rejouable) |
| `12_assistant.sql` | superutilisateur puis `svc_assistant` | extension `vector` dans le schéma `assistant` ; `chunks` (passages FAQ et fiches, `vector`, `tsvector` français) |
| `13_deliveries.sql` | `svc_orders` | `orders.ship_address`, `ship_postal_code`, `ship_city` (adresse saisie au paiement) ; `couriers` (profil du livreur, `courier_id` = compte Auth) ; `deliveries` (commande confiée à un livreur, code client à 4 chiffres, essais, statut `assigned`/`delivered`/`failed`/`locked`, une seule en cours par commande) |
| `demo_explain.sql` | `svc_orders` (à la main) | EXPLAIN avant / après index et élagage de partitions |
| [cron/](cron/README.md) | superutilisateur (Ofelia) | appels nocturnes des fonctions de `10_maintenance.sql` |

Il n'y a pas de fichier `06_*.sql` : la numérotation saute de 05 à 07.

## 4. Fonctionnement technique et fonctionnel

- **Propriété des objets** : chaque fichier de service commence par `SET ROLE svc_<nom>; SET search_path = <nom>;`
  et finit par `RESET ROLE`. Les objets appartiennent donc au service, et les droits par défaut posés par l'init
  donnent `SELECT` à `backup_ro`.
- **Outbox** (01, 02, 03) : `aggregate_type` (défaut = nom du schéma) choisit le topic `watchstore.<aggregate_type>.v1`,
  `aggregate_id` est la clé Kafka, `payload` contient l'enveloppe complète. `GRANT USAGE ON SCHEMA` + `GRANT SELECT
  ON outbox TO svc_cdc` permettent l'instantané initial de Debezium. Index `idx_outbox_created` pour la purge.
- **Partitions** (01) : `orders` et `order_lines` par mois, de `now() - 12 mois` à `now() + 3 mois`, plus `DEFAULT`.
- **Exactement une fois côté Spark Structured Streaming** (05) : la clé naturelle `(window_start, metric)` rend une fenêtre rejouée sans effet
  (upsert) ; `alerts.alert_id` est un hachage déterministe (type + clé + fenêtre). `kpi_windows.batch_id` est un
  vestige : le temps réel écrit toujours 0. `avg_basket_cents` est autorisée mais jamais écrite (calcul côté API).
- **Audit** (09) : même un `svc_logs` compromis ne peut ni modifier ni effacer ; `REVOKE UPDATE, DELETE, TRUNCATE`.
- **Maintenance** (10) : fonctions `SECURITY DEFINER`, `SET search_path = <schéma>, pg_temp`, `EXECUTE` retiré à
  `PUBLIC` ; `purge_outbox` ne supprime rien tant que le slot `watchstore_outbox_slot` n'existe pas.

## 5. Flux de données et interactions

| Table | Écrit par | Lu par |
|---|---|---|
| `orders.*` | `services/orders-service` (Saga) | `services/orders-service`, Debezium (outbox), `backup_ro` |
| `inventory.*` | `services/stock-service`, `07_seed_reference.sql` | `services/stock-service`, Debezium, lake (`extract_reference.py`, `warehouses`) |
| `payments.*` | `services/payment-service` | Debezium, `backup_ro` |
| `auth.*` | `services/auth-service`, `seed-auth` | `services/auth-service` |
| `analytics.*` | Spark Structured Streaming (`data/spark-streaming/`) | `data/dashboard-api` (dont `/v1/fraud/customers/{id}` sur `alerts`), Grafana, `tools/traffic-generator` |
| `shop.*` | `services/shop-service` (inscription, connexion, sessions) | `services/shop-service`, `backup_ro` |
| `audit.events` | consommateur Kafka de `services/logs-service` | `services/logs-service` (`/v1/audit`, `/v1/audit/verify`) |

## 6. Démarrage et exécution

Exécution automatique : `make up` sur un volume vide. Rejouer : `make reset && make up`. Fichier isolé sur une base
existante (attention, la plupart ne sont pas idempotents : `CREATE TABLE` sans `IF NOT EXISTS`) :

```bash
docker compose exec postgres psql -U postgres -d watchstore -v ON_ERROR_STOP=1 -f /sql/10_maintenance.sql
```

`10_maintenance.sql` est idempotent (`CREATE OR REPLACE`) ; pour le reste, utiliser [`../migrations/`](../migrations/README.md).

## 7. Exemples pratiques

```bash
# Démonstration EXPLAIN (livrable volet 1)
docker compose exec postgres psql -U postgres -d watchstore -f /sql/demo_explain.sql

# Stock disponible
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT * FROM inventory.stock_available WHERE product_id = 'WS-000001'"

# Dernières alertes du temps réel
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT alert_type, severity, subject_id, detected_at FROM analytics.alerts ORDER BY detected_at DESC LIMIT 5"

# Audit : la suppression est refusée
docker compose exec postgres psql -U postgres -d watchstore -c "SET ROLE svc_logs; DELETE FROM audit.events"
# ERROR:  permission denied for table events
```

## 8. Guide de navigation et de maintenance

- Ajouter une table : dans le fichier du service, entre `SET ROLE` et `RESET ROLE` ; puis une migration pour les
  bases existantes.
- Ajouter un service : un nouveau fichier numéroté (ex. `12_search.sql`) avec `SET ROLE svc_search` ; le schéma
  existe déjà grâce à `PG_SERVICE_SCHEMAS` (exemple réel : `11_shop.sql`, schéma `shop` ajouté à la liste).
- `11_shop.sql` échoue à l'init (`role "svc_shop" does not exist`) si `shop` manque dans `PG_SERVICE_SCHEMAS` d'un
  `.env` ancien : ajouter `shop` et `SHOP_DB_PWD` (voir `.env.example`).
- Ajouter un entrepôt ou une montre d'exemple : `07_seed_reference.sql` (et `data/databases/mongo/seed/` pour la montre).
- Nouvelle valeur d'énumération (`order_status`, `alert_type`) : à répercuter dans les contrats et le code ; pour
  `alert_type`, la contrainte s'appelle `alerts_alert_type_check` (recréée par la migration `2026-11-03_shop_fraude.sql`).
- `08_publication_cdc.sql` dépend de 01 à 03 ; `09_audit.sql` dépend des rôles `svc_logs` et `backup_ro`.
- Pièges : `CREATE INDEX` sur une table partitionnée crée l'index sur chaque partition ; une partition manquante
  envoie les lignes dans `DEFAULT`, ce qui bloque ensuite la création de cette partition.

---
Parent : [data/databases/postgres](../README.md) · Sous-dossier : [cron](cron/README.md)
