# Service inventory (Python / FastAPI)

Entrepôts, quantités, réservations tout ou rien, compensation (release) et confirmation.

| | |
|---|---|
| Contrat | `contracts/openapi/inventory.v1.yaml` |
| Données | PostgreSQL, schéma `inventory` (rôle dédié `svc_inventory`, DDL `data/databases/postgres/sql/02_inventory.sql`, données `07_seed_reference.sql`) |
| Modèles | `app/schemas/contract_models.py`, généré depuis le contrat (ne pas modifier, la CI le compare) |
| Transverse | `libs/python/watchstore_common` (sécurité, logs, télémétrie, résilience, outbox, tâches périodiques) |
| Décisions | ADR-012 (Saga, expiration des réservations), ADR-018 (outbox + CDC) |
| Image | `services/<service>/Dockerfile`, `watchstore/inventory:dev` |

```bash
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
```

---

## 1. Présentation et rôle

Inventory est le service **Stock** :

- **Niveaux de stock** par couple (produit, entrepôt) : `on_hand` (physique), `reserved`, `available =
  on_hand - reserved`, seuil de réassort `reorder_threshold`.
- **Réservations** pour la Saga d'Orders : réservation **tout ou rien** (`POST /v1/reservations`),
  **libération** (compensation) et **confirmation** (la montre sort du stock), toutes idempotentes.
- **Expiration** : une tâche de fond libère les réservations `active` dont `expires_at` (15 min après la
  création) est dépassé.
- **Lectures** pour le front, la logistique et le Catalogue : entrepôts avec taux de remplissage, stocks
  bas, stock d'un produit ; **écriture** du stock absolu (réception, stock initial d'un nouveau produit).

Chaque modification écrit un événement dans `inventory.outbox` portant **l'état complet** de la ligne et la
capacité de l'entrepôt, pour que Spark Structured Streaming (rupture, remplissage d'entrepôt) n'ait jamais à interroger la base.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  O["orders (svc-orders)<br/>Saga"] -->|"POST /v1/reservations<br/>/confirm, /release (direct :8000)"| I["inventory<br/>(FastAPI)"]
  CAT["catalog PHP (svc-catalog)"] -->|"GET/PUT /v1/inventory/{id}<br/>(direct :8000)"| I
  FRONT["Front SolidJS"] -->|"GET /v1/inventory/low-stock<br/>via Traefik :8080"| I
  ADM["admin / logistics"] -->|"PUT /v1/inventory/{id}, GET /v1/warehouses"| I
  I -->|"SQL asyncpg"| PG[("PostgreSQL<br/>schéma inventory + outbox")]
  PG -->|"WAL, Debezium"| K[["Kafka<br/>watchstore.inventory.v1"]]
  K --> F["Spark Streaming : low_stock_alert,<br/>warehouse_fill, kpi_realtime"]
  K --> L["Lake PySpark"]
  I -.->|"logs, /metrics, OTLP"| OBS["Fluent Bit, Prometheus, OTel"]
```

| Sens | Qui / quoi | Protocole | Détail |
|---|---|---|---|
| Entrant | orders (`svc-orders`, scope `inventory:reserve`) | HTTP direct | réservations, confirmation, libération |
| Entrant | catalog (`svc-catalog`, scope `inventory:init`) | HTTP direct | `GET /v1/inventory/{id}` (stock affiché), `PUT` (stock initial) |
| Entrant | front et utilisateurs | HTTP via Traefik `:8080` | préfixes `/v1/inventory`, `/v1/warehouses`, `/v1/reservations` (`api-chain`) |
| Sortant | PostgreSQL | SQL (pool 2 à 10) | schéma `inventory` |
| Sortant (indirect) | Kafka | CDC Debezium sur `inventory.outbox` | `watchstore.inventory.v1`, clé = `warehouse_id` |

Inventory n'appelle aucun autre service.

## 3. Structure détaillée

```
services/stock-service/
├── README.md
├── compose.yaml          conteneur inventory
├── pyproject.toml        métadonnées Python, extras dev, réglages pytest
├── requirements.txt      dépendances d'exécution (uvicorn)
├── app/
│   ├── __init__.py
│   ├── main.py             POINT D'ENTRÉE : app FastAPI, lifespan (pool, tâche d'expiration), routers
│   ├── routers/            endpoints /v1/reservations, /v1/warehouses, /v1/inventory (controller)
│   ├── schemas/            contract_models.py GÉNÉRÉ depuis contracts/openapi/inventory.v1.yaml (dto)
│   ├── services/           réservations, release, confirm, expiration ; niveaux et entrepôts
│   ├── repositories/       SQL du schéma inventory + outbox
│   └── core/               Settings, pool PostgreSQL
└── tests/
    ├── test_expiry.py        tâche de fond d'expiration
    └── test_reservations.py  POST /v1/reservations, même clé en concurrence
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : image `watchstore/inventory:dev`, variables, clé publique JWT, labels Traefik et Prometheus, logs Fluent Bit. |
| `pyproject.toml` | **Config** : dépendance editable vers `watchstore_common`, extras dev, réglages pytest. |
| `requirements.txt` | **Config** : `uvicorn[standard]`. |
| `app/main.py` | **Point d'entrée** : application, lifespan, `expire_reservations()` (passage de la tâche de fond), inclusion des routers. Voir [app/README.md](app/README.md). |
| `app/routers/` | Routes et contrôle des rôles, sans logique métier. |
| `app/services/` | `reservation_service.py` (`reserve`, `close_reservation`, `expire_reservations`), `stock_service.py` (entrepôts, niveaux). |
| `app/repositories/stock_repository.py` | Toutes les requêtes SQL, `outbox()`, `IDEM_CONSTRAINT`. |
| `app/core/` | `Settings` et pool asyncpg. |
| `app/schemas/contract_models.py` | **Généré** : `Warehouse`, `StockLevel`, `Reservation`, `ReservationState`... (seul `Warehouse` est importé). |
| `tests/` | Voir [tests/README.md](tests/README.md). |

Dossiers non créés : `clients/` (le Stock n'appelle aucun autre service), `models/` (tables décrites en SQL dans `data/databases/postgres/sql/02_inventory.sql`, lignes asyncpg manipulées telles quelles), `security/` (JWT et rôles vérifiés par `watchstore_common.security`), `exceptions/` (seul le format commun `ApiError` de `watchstore_common.errors` est utilisé).

## 4. Fonctionnement technique et fonctionnel

### Routes

| Route | Rôles (scope compte technique) | Comportement |
|---|---|---|
| `POST /v1/reservations` | `admin`, `service_account` (`inventory:reserve`) | En-tête `Idempotency-Key` obligatoire, corps `{order_id, lines:[{product_id, quantity}]}`. 201 `{reservation_id, status:"active"}` ; clé déjà vue : 200 avec la réservation existante (quel que soit son statut), y compris pour une requête simultanée avec la même clé ; 409 `INSUFFICIENT_STOCK`. |
| `POST /v1/reservations/{id}/release` | idem | Compensation : `reserved` diminue ; statut `released` ; événement `stock_released`. |
| `POST /v1/reservations/{id}/confirm` | idem | Sortie de stock : `reserved` et `on_hand` diminuent ; statut `confirmed` ; événement `stock_shipped`. |
| `GET /v1/warehouses` | `admin`, `analyst`, `logistics` | Entrepôts + `units_on_hand`, `fill_pct`, `status` (`saturation_proche` si `fill_pct >= alert_threshold_pct`, sinon `normal`). |
| `GET /v1/inventory/low-stock` | `admin`, `catalog_manager`, `analyst`, `logistics` | Lignes de `stock_available` avec `available <= reorder_threshold`. |
| `GET /v1/inventory/{product_id}` | mêmes + `service_account` | Stock du produit par entrepôt (vue `stock_available`). |
| `PUT /v1/inventory/{product_id}` | `admin`, `logistics`, `service_account` (`inventory:init`) | Corps `{reason, levels:[{warehouse_id, on_hand, reorder_threshold?}]}` ; `on_hand` est une **valeur absolue** (upsert) ; événement `stock_changed`. |

### Règles métier

- **Tout ou rien** : toutes les lignes d'une réservation sont traitées dans une transaction ; une seule
  ligne impossible annule tout (409).
- **Choix d'entrepôt** : pour chaque ligne, l'entrepôt qui a le plus de disponible et au moins la quantité
  demandée ; une ligne n'est **jamais répartie** sur plusieurs entrepôts.
- **Garde SQL** : `reserve_line()` (PL/pgSQL) fait `UPDATE ... WHERE on_hand - reserved >= qty` et lève
  `P0001` sinon (converti en 409) ; contrainte `CHECK (reserved <= on_hand)`.
- **Idempotence** : `reservations.idem_key` UNIQUE (`resa-<order_id>` côté Orders) ; deux requêtes simultanées
  avec la même clé : l'`INSERT` de la seconde attend le commit de la première puis viole la contrainte
  `reservations_idem_key_key`, sa transaction est annulée (rien n'est réservé deux fois) et elle renvoie la
  réservation enregistrée (200) ; `close_reservation` relit le
  statut **sous `FOR UPDATE`** et renvoie l'état tel quel s'il n'est plus `active` (release, confirm et
  expiration rejouables sans double effet).
- **Expiration** (`expire_reservations`, tâche `reservations_expire`) : toutes les
  `RESERVATION_SWEEP_INTERVAL_S` (60 s), au plus `RESERVATION_SWEEP_BATCH_SIZE` (100) réservations
  `active` avec `expires_at < now()` (index `idx_resa_expiring`) passent à `expired`, stock rendu, événement
  `stock_released` avec `reason: "expired"` et `order_id`. Une erreur sur l'une n'arrête pas les suivantes.
- **Journal des mouvements** : `stock_movements` reçoit `release` (+quantité) ou `shipment` (−quantité).

### Événements outbox (`watchstore.inventory.v1`, clé `warehouse_id`)

| `event_type` | Déclencheur | `payload` (en plus de l'état complet `product_id`, `warehouse_id`, `on_hand`, `reserved`, `available`, `reorder_threshold`, `capacity_units`) |
|---|---|---|
| `stock_reserved` | réservation, par ligne | `quantity` |
| `stock_released` | libération ou expiration, par ligne | `quantity` (+ `reason: "expired"`, `order_id` à l'expiration) |
| `stock_shipped` | confirmation, par ligne | `quantity` |
| `stock_changed` | `PUT /v1/inventory/{id}`, par entrepôt | `reason` |

### Données (schéma `inventory`)

| Objet | Contenu |
|---|---|
| `warehouses` | `warehouse_id` `WH-XXX`, `kind` (`main`, `boutique`, `secure_vault`), `capacity_units`, `alert_threshold_pct` (90 par défaut). Démo : `WH-REI`, `WH-PAR`, `WH-LYO`. |
| `stock_levels` | PK `(product_id, warehouse_id)`, `on_hand`, `reserved`, `reorder_threshold` (2 par défaut), `version` |
| `stock_available` (vue) | `product_id`, `warehouse_id`, `on_hand`, `reserved`, `available = on_hand - reserved`, `reorder_threshold`, `version` (schéma `StockLevel` du contrat ; base existante : `data/databases/postgres/migrations/2026-11-05_inventory_stock_version.sql`) |
| `reservations` | `status` (`active`, `confirmed`, `released`, `expired`), `idem_key` UNIQUE, `expires_at` = création + 15 min |
| `reservation_lines` | produit, entrepôt choisi, quantité |
| `stock_movements` | journal des mouvements (`reason` enum) |
| `outbox` | événements, `aggregate_id` = `warehouse_id` (texte) |

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant O as Orders (Saga)
  participant I as Inventory
  participant DB as PostgreSQL inventory
  participant K as Kafka (Debezium)
  O->>I: POST /v1/reservations (Idempotency-Key resa-ID)
  I->>DB: idem_key déjà vu ? sinon TX : reservations + reserve_line() + reservation_lines + outbox stock_reserved
  I-->>O: 201 reservation_id | 409 INSUFFICIENT_STOCK
  alt paiement capturé
    O->>I: POST /v1/reservations/ID/confirm
    I->>DB: TX FOR UPDATE : reserved-, on_hand-, mouvement shipment, outbox stock_shipped, confirmed
  else paiement refusé
    O->>I: POST /v1/reservations/ID/release
    I->>DB: TX FOR UPDATE : reserved-, mouvement release, outbox stock_released, released
  end
  Note over I,DB: toutes les 60 s : réservations active expirées -> expired (stock rendu)
  DB-->>K: WAL -> watchstore.inventory.v1 -> Spark Streaming (rupture, remplissage) et lake
```

## 6. Démarrage et exécution

Prérequis : `make init`, PostgreSQL initialisé (rôle `svc_inventory`, `02_inventory.sql`, entrepôts et stock
de démo `07_seed_reference.sql`). Aucun autre service requis.

```bash
make up                            # socle (inventory inclus)
make restart s=inventory           # après modification du code
make logs s=inventory
cd services/stock-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
```

| Variable (conteneur) | Rôle | Défaut / source |
|---|---|---|
| `SERVICE_NAME` | nom dans logs et traces | `inventory` |
| `LOG_LEVEL`, `TZ` | niveau de log, fuseau | `INFO`, `Europe/Paris` (`.env`) |
| `DATABASE_URL` | connexion PostgreSQL | `postgresql://svc_inventory:${INVENTORY_DB_PWD}@postgres:5432/${POSTGRES_DB}` |
| `JWT_PUBLIC_KEY_PATH` | clé publique RS256 | `/run/secrets/jwt_public.pem` |
| `OTLP_ENDPOINT` | traces | `otel-collector:4317` |
| `AUTH_URL` | posée par le compose (non utilisée par le code) | `http://auth:8000` |
| `RESERVATION_SWEEP_INTERVAL_S` | intervalle de la tâche d'expiration (0 = désactivée) | `${INVENTORY_RESERVATION_SWEEP_INTERVAL_S:-60}` |
| `RESERVATION_SWEEP_BATCH_SIZE` | réservations par passage | `${INVENTORY_RESERVATION_SWEEP_BATCH_SIZE:-100}` |

## 7. Exemples pratiques

```bash
# Jeton logistics (mot de passe = DEMO_PASSWORD du .env)
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"logistics@watchstore.local","password":"<DEMO_PASSWORD>"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -s http://localhost:8080/v1/inventory/WS-000001 -H "Authorization: Bearer $TOKEN"
# [{"product_id":"WS-000001","warehouse_id":"WH-REI","on_hand":130,"reserved":0,"available":130,"reorder_threshold":20,"version":3}, ...]

curl -s http://localhost:8080/v1/warehouses -H "Authorization: Bearer $TOKEN"
# [{"warehouse_id":"WH-REI",...,"units_on_hand":...,"fill_pct":...,"status":"normal"}, ...]

# Réapprovisionner (valeurs absolues, par entrepôt) : réarme aussi l'alerte de rupture dans Spark Structured Streaming
curl -X PUT http://localhost:8080/v1/inventory/WS-000001 -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"reason":"reception","levels":[{"warehouse_id":"WH-REI","on_hand":50},{"warehouse_id":"WH-PAR","on_hand":10}]}'
# {"product_id":"WS-000001","updated":2}
```

```sql
SELECT status, count(*) FROM inventory.reservations GROUP BY status;
SELECT * FROM inventory.stock_available WHERE available <= reorder_threshold ORDER BY available;
SELECT reason, sum(delta) FROM inventory.stock_movements GROUP BY reason;
```

Scénarios : `make demo-rupture` (rafale sur `WS-000001` → alerte de rupture) ; `make chaos-stock` (service
arrêté 60 s → disjoncteur d'Orders ouvert).

| Pour... | Ouvrir |
|---|---|
| la règle de choix d'entrepôt | `app/repositories/stock_repository.py`, `best_warehouse` (requête `ORDER BY available DESC`) |
| la garde « stock suffisant » | `data/databases/postgres/sql/02_inventory.sql`, `reserve_line()` |
| la durée de vie d'une réservation | `02_inventory.sql`, `expires_at DEFAULT now() + interval '15 minutes'` |

## 8. Guide de navigation et de maintenance

- Nouvelle route : contrat `contracts/openapi/inventory.v1.yaml` → modèles régénérés → `app/routers/`, `app/services/`, `app/repositories/` ;
  nouveau préfixe : label Traefik de `compose.yaml`.
- Nouvel événement : passer par `outbox()` pour garder l'état complet dans le `payload` (Spark Structured Streaming en dépend).
- Changer le TTL des réservations : `02_inventory.sql` (+ migration) ; garder
  `ORDERS_RECONCILE_PENDING_AFTER_S` inférieur.
- Logs : `make logs s=inventory` ; Loki `{service="inventory"} | json | msg="reservation_expired"` ;
  événements `reservations_expire_started`, `reservation_expired`, `reservations_expired`,
  `reservation_expire_failed`, `reservations_expire_failed`.
- Pièges :
  - `PUT /v1/inventory/{id}` remplace `on_hand` (valeur absolue), il n'ajoute pas.
  - `make test` (racine) ne lance pas les tests d'inventory (boucle `auth orders payments logs`) ; la CI les lance.

---

Liens : [README racine](../../README.md) · [services/](../README.md) · [app/](app/README.md) · [tests/](tests/README.md) ·
[Saga côté Orders](../orders-service/README.md)
