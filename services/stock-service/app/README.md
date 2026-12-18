# services/stock-service/app : code du service Stock

## 1. Présentation et rôle

Paquet Python `app` du service inventory, copié dans l'image et servi par `uvicorn app.main:app` (port
8000). Il gère les routes de stock et d'entrepôts, les réservations tout ou rien pour la Saga d'Orders
(réserver, libérer, confirmer), la tâche de fond d'expiration des réservations et l'écriture des
événements outbox. Il ne parle qu'à PostgreSQL (schéma `inventory`).
Le code est rangé selon le découpage du cours : un dossier par couche, chaque dossier est un paquet Python.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  IN["orders, catalog (direct :8000)<br/>front, admin (Traefik)"] -->|HTTP| RT["routers/<br/>reservations, inventory"]
  MAIN["main.py<br/>app + lifespan"] --> RT
  TASK["tâche reservations_expire<br/>(watchstore_common.periodic)"] --> MAIN
  RT --> SV["services/<br/>reservation_service, stock_service"]
  MAIN --> SV
  SV --> RP["repositories/<br/>stock_repository"]
  RP -->|"SQL asyncpg"| PG[("inventory.*<br/>+ outbox")]
  MAIN --> CO["core/<br/>config, database"]
  LIB["watchstore_common<br/>app_factory, security, events, periodic, logs"] -.-> MAIN & RT & SV & RP
  PG -->|Debezium| K[["watchstore.inventory.v1"]]
```

Entrant : HTTP (Orders, Catalog, front), tests de `../tests/`. Sortant : PostgreSQL ; indirectement Kafka.

## 3. Structure détaillée

```
app/
├── __init__.py                 paquet (docstring seule)
├── main.py                     POINT D'ENTRÉE : create_app, lifespan, include_router
├── routers/
│   ├── reservations.py         /v1/reservations, .../release, .../confirm
│   └── inventory.py            /v1/warehouses, /v1/inventory/low-stock, /v1/inventory/{id}
├── schemas/
│   └── contract_models.py      GÉNÉRÉ, ne pas modifier
├── services/
│   ├── reservation_service.py  reserve, close_reservation, expire_reservations
│   └── stock_service.py        entrepôts (fill_pct, status), niveaux, set_stock
├── repositories/
│   └── stock_repository.py     SQL du schéma inventory + outbox()
└── core/
    ├── config.py               Settings
    └── database.py             pool asyncpg
```

Équivalence avec un projet Spring Boot :

| Python (ici) | Spring Boot |
|---|---|
| `routers/` | `controller` |
| `schemas/` | `dto` |
| `services/` | `service` |
| `repositories/` | `repository` |
| `core/` | `config` |

Dossiers non créés : `clients/` (le Stock n'appelle aucun autre service), `models/` (tables décrites en SQL
dans `data/databases/postgres/sql/02_inventory.sql`, lignes asyncpg manipulées telles quelles), `security/`
(JWT et rôles vérifiés par `watchstore_common.security`), `exceptions/` (seul `ApiError` de
`watchstore_common.errors` est utilisé).

| Dossier / fichier | Rôle |
|---|---|
| `main.py` | **Point d'entrée** : `create_app`, `lifespan` (pool 2 à 10, tâche périodique `reservations_expire`), `expire_reservations()` (un passage de la tâche, délègue au service), inclusion des routers. |
| `routers/` | Routes, contrôle des rôles et des scopes (`inventory:reserve`, `inventory:init`). Aucune logique métier. Le pool est lu dans `request.app.state.pool`. |
| `schemas/contract_models.py` | **Généré** depuis `contracts/openapi/inventory.v1.yaml` (`Warehouse`, `StockLevel`, `Reservation`, `ReservationState`, enums) ; comparé par la CI. |
| `services/reservation_service.py` | `reserve`, `close_reservation`, `expire_reservations` (voir section 4). |
| `services/stock_service.py` | `warehouses` (status `saturation_proche` / `normal`), `low_stock`, `product_stock`, `set_stock`. |
| `repositories/stock_repository.py` | Toutes les requêtes SQL ; `outbox()` ; `IDEM_CONSTRAINT`. |
| `core/config.py` | `Settings` (intervalle et lot d'expiration). `core/database.py` : `create_pool`. |

## 4. Fonctionnement technique et fonctionnel

| Fonction | Responsabilité |
|---|---|
| `stock_repository.outbox(conn, warehouse_id, event_type, product_id, extra)` | Relit la ligne de stock + `capacity_units` de l'entrepôt et écrit l'enveloppe dans `inventory.outbox` (`source="inventory-service"`, clé `warehouse_id`). |
| `reservation_service.reserve` | Rejeu si `idem_key` connu (200) ; sinon transaction : `reservations`, puis par ligne choix de l'entrepôt au plus grand disponible, `reserve_line()`, `reservation_lines`, outbox `stock_reserved`. 409 `INSUFFICIENT_STOCK` si une ligne échoue. Requête simultanée avec la même clé : violation de `reservations_idem_key_key` (`IDEM_CONSTRAINT`) interceptée, transaction annulée, réservation existante renvoyée (200). |
| `reservation_service.close_reservation(pool, reservation_id, to_status, event, extra)` | Statut relu `FOR UPDATE` ; idempotent si déjà fermé ; `released`/`expired` rendent `reserved`, `confirmed` diminue aussi `on_hand` ; `stock_movements` ; outbox par ligne. 404 si inconnue. |
| `reservation_service.expire_reservations(pool, batch_size)` | Un passage de la tâche de fond : lot de réservations `active` expirées, une transaction chacune via `close_reservation(..., "expired", "stock_released", {"reason":"expired", ...})`. Renvoie le nombre expiré. |
| `stock_service.warehouses`, `low_stock`, `product_stock` | Lectures SQL (`warehouses` + agrégat, vue `stock_available` : colonnes du schéma `StockLevel`, `version` comprise). |
| `stock_service.set_stock` | Upsert absolu de `on_hand` (et `reorder_threshold` optionnel, `version + 1`), outbox `stock_changed` par entrepôt. |

## 5. Flux de données et interactions

Requête JSON → router → service → transaction asyncpg (tables `stock_levels`, `reservations`, `reservation_lines`,
`stock_movements`, via `repositories/`) → `outbox()` dans la même transaction → réponse JSON. Debezium publie
ensuite l'outbox dans `watchstore.inventory.v1`, lu par Spark Structured Streaming (`low_stock_alert`, `warehouse_fill`,
`KpiRealtimeJob`) et le lake. La tâche `reservations_expire` suit le même chemin sans requête HTTP.

## 6. Démarrage et exécution

Lancé par `make up` / `make restart s=inventory`. Hors Docker :
`cd services/stock-service && DATABASE_URL=... JWT_PUBLIC_KEY_PATH=... uvicorn app.main:app --port 8000`.
Variables : `DATABASE_URL`, `JWT_PUBLIC_KEY_PATH`, `RESERVATION_SWEEP_INTERVAL_S` (60, 0 = désactivée),
`RESERVATION_SWEEP_BATCH_SIZE` (100) ; tableau complet dans [../README.md](../README.md), section 6.

## 7. Exemples pratiques

| Pour... | Modifier |
|---|---|
| la règle de choix d'entrepôt | `stock_repository.best_warehouse` (`ORDER BY available DESC LIMIT 1`) |
| le contenu des événements de stock | `stock_repository.outbox()` |
| le seuil de « saturation proche » | colonne `warehouses.alert_threshold_pct` (comparée dans `stock_service.warehouses()`) |
| désactiver l'expiration (débogage) | `INVENTORY_RESERVATION_SWEEP_INTERVAL_S=0` dans `.env` |

```bash
curl -s -X POST http://localhost:8080/v1/reservations/<id>/release -H "Authorization: Bearer $ADMIN_TOKEN"
# {"reservation_id":"<id>","status":"released"}   (renvoyé tel quel si déjà fermée)
```

## 8. Guide de navigation et de maintenance

- Nouvelle route : contrat → régénérer `schemas/contract_models.py` → route dans `routers/` → logique dans
  `services/` → SQL dans `repositories/`.
- Garder toute écriture de stock dans une transaction qui appelle `outbox()`.
- `close_reservation` est partagé par release, confirm et l'expiration : un changement s'applique aux trois.
- Logs : `make logs s=inventory` ; Loki `{service="inventory"}`.
- Ne pas éditer `schemas/contract_models.py` (régénérer avec `make gen`).

---

Liens : [README parent (services/stock-service)](../README.md) · [tests](../tests/README.md)
