# services/orders-service/app : code du service Commandes

## 1. Présentation et rôle

Paquet Python `app` du service orders, copié dans l'image (`COPY ${SERVICE_DIR}/app ./app`) et servi par
`uvicorn app.main:app` sur le port 8000. Il contient les routes HTTP, la Saga orchestrée de création de
commande, la réconciliation des commandes `pending` et tout l'accès SQL au schéma `orders` (avec l'outbox).
Il communique avec Auth (jeton technique), Catalog (GraphQL), Inventory et Payments (HTTP), et PostgreSQL.
Le code est rangé selon le découpage du cours : un dossier par couche, chaque dossier est un paquet Python.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  TR["Traefik / catalog / boutique"] -->|HTTP| RT["routers/<br/>orders, customers"]
  MAIN["main.py<br/>app + lifespan"] --> RT
  RT --> SV["services/<br/>saga, order_service, pagination"]
  SV --> RP["repositories/<br/>order_repository, customer_repository"]
  RP --> MD["models/<br/>order_status"]
  SV --> CL["clients/<br/>service_clients"]
  CL -->|"ResilientClient HTTP"| EXT["catalog GraphQL<br/>inventory<br/>payments"]
  CL -->|"ServiceTokenProvider"| AUTH["auth"]
  RP -->|"SQL asyncpg"| PG[("PostgreSQL<br/>schéma orders + outbox")]
  MAIN --> CO["core/<br/>config, database"]
  LIB["libs/python/watchstore_common"] -.-> MAIN & RT & SV & RP
```

Dépendances entrantes : requêtes HTTP (Traefik, appel direct de `svc-catalog` et de la boutique), tests de `../tests/`.
Dépendances sortantes : `watchstore_common` (app_factory, security, resilience, service_token, events,
periodic, logs, errors), PostgreSQL (SQL), catalog / inventory / payments / auth (HTTP).

## 3. Structure détaillée

```
app/
├── __init__.py              paquet (docstring seule)
├── main.py                  POINT D'ENTRÉE : create_app, lifespan, include_router
├── routers/
│   ├── orders.py            /v1/orders, /v1/orders/{id}, PATCH .../status, /v1/order-lines/exists
│   └── customers.py         /v1/customers (POST, GET ?email=)
├── schemas/
│   └── contract_models.py   GÉNÉRÉ, ne pas modifier
├── services/
│   ├── saga.py              Saga + réconciliation
│   ├── order_service.py     lectures, clients, changement manuel de statut (audit)
│   └── pagination.py        curseur opaque de GET /v1/orders
├── clients/
│   └── service_clients.py   trois ResilientClient + jeton svc-orders
├── repositories/
│   ├── order_repository.py  SQL des commandes + outbox
│   └── customer_repository.py  SQL de la table customers
├── models/
│   └── order_status.py      machine à états des changements manuels
├── core/
│   ├── config.py            Settings
│   └── database.py          pool asyncpg
└── exceptions/
    └── errors.py            IdempotencyConflict
```

Équivalence avec un projet Spring Boot :

| Python (ici) | Spring Boot |
|---|---|
| `routers/` | `controller` |
| `schemas/` | `dto` |
| `services/` | `service` |
| `clients/` | `client` |
| `repositories/` | `repository` |
| `models/` | `entity` |
| `core/` | `config` |
| `exceptions/` | `exception` (+ `@ControllerAdvice`) |

| Dossier / fichier | Rôle |
|---|---|
| `main.py` | **Point d'entrée** : `create_app`, `lifespan` (pool asyncpg 2 à 10, `OrderSaga` avec les trois clients, tâche `orders_reconcile`), inclusion des routers. Rien d'autre. |
| `routers/` | Routes HTTP, validation par les modèles du contrat, contrôle des rôles (`require_role`, scope des comptes techniques). Aucune logique métier : chaque route appelle un service. Le pool et la Saga sont lus dans `request.app.state`. |
| `schemas/contract_models.py` | **Généré** par `datamodel-codegen` depuis `contracts/openapi/orders.v1.yaml` ; comparé par la CI. Utilisés ici : `CreateOrderRequest`, `StatusChangeRequest`. |
| `services/saga.py` | `OrderSaga.run` (étapes 1 à 5), `reconcile_pending` / `reconcile`, helpers `_reserve`, `_priced_lines`, `_compensate`, `_finish`, `_replay`, `_result` ; `SagaResult` ; `_unexpected` (4xx imprévu → 502), `_expect`, `json_loads`. |
| `services/order_service.py` | `create_customer` (409 `EMAIL_TAKEN`), `find_customer`, `list_orders` (borne 1..100, 30 jours par défaut), `get_order`, `change_status` (422 `REASON_REQUIRED`, journal d'audit), `product_was_ordered`. |
| `services/pagination.py` | `encode_cursor` / `decode_cursor` (422 `INVALID_CURSOR`). |
| `clients/service_clients.py` | `build_clients(settings)` : `ResilientClient` catalog, inventory, payments avec le `ServiceTokenProvider` du compte `svc-orders` (ADR-012). |
| `repositories/order_repository.py` | `create_pending_order`, `transition`, `save_response`, `attach_ids`, `change_status`, `load_order`, `find_by_idempotency_key`, `list_orders`, `product_was_ordered`, `order_lines`, `stale_pending_orders`. Réexporte `MANUAL_TRANSITIONS`, `check_transition`, `IdempotencyConflict`. |
| `repositories/customer_repository.py` | `insert_customer`, `find_by_email`. |
| `models/order_status.py` | `MANUAL_TRANSITIONS` et `check_transition` (409 `INVALID_STATUS_TRANSITION`). Les tables sont décrites en SQL dans `data/databases/postgres/sql/01_orders.sql`. |
| `core/config.py` | `Settings(BaseServiceSettings)` : URL des services, compte `svc-orders`, réglages de résilience et de réconciliation, lus dans l'environnement. |
| `core/database.py` | `create_pool(settings)`. |
| `exceptions/errors.py` | `IdempotencyConflict`. Le format d'erreur commun `{code, message, trace_id}` vient de `watchstore_common.errors`. |

Pas de dossier `security/` : le JWT et les rôles sont vérifiés par `watchstore_common.security.require_role`, sans code propre au service.

## 4. Fonctionnement technique et fonctionnel

- **routers/** reçoivent et valident (modèles du contrat), contrôlent les rôles, délèguent la création de
  commande à `app.state.saga.run` et rendent la réponse figée (`JSONResponse` avec le code d'origine,
  en-tête `Idempotent-Replayed` sur un rejeu).
- **services/saga.py** enchaîne : prix (GraphQL `productsByIds`) → commande `pending` → réservation
  (`resa-<order_id>`) → paiement (`pay-<order_id>`, avec `customer_id` et le bloc `payment` sans ses champs vides :
  empreinte de carte et payment method Stripe éventuels, venus de la boutique) → confirmation (`paid`, 201) ou libération
  (`payment_failed`, 402). Échec de confirmation après paiement : réponse 202, la réconciliation finalise.
  La réconciliation est protégée par le verrou consultatif `RECONCILE_LOCK = 0x57410001`.
- **repositories/order_repository.py** garantit l'atomicité : chaque changement d'état écrit statut + historique + outbox (+
  réponse figée) dans **une** transaction ; `transition(only_from=("pending",))` empêche une double
  finalisation ; `change_status` applique la machine à états de `models/order_status.py` et ajoute `shipment_created`
  (topic `watchstore.shipments.v1`) à l'expédition.

Détail complet (diagramme de séquence, idempotence, retries, disjoncteurs, outbox) : [../README.md](../README.md), section 4.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant M as routers.orders.create_order
  participant S as services.saga.OrderSaga
  participant R as repositories.order_repository
  participant X as catalog / inventory / payments
  M->>S: run(idem_key, CreateOrderRequest)
  S->>R: find_by_idempotency_key (rejeu ?)
  S->>X: productsByIds
  S->>R: create_pending_order (outbox order_created)
  S->>X: reservations, payments, confirm | release
  S->>R: transition (statut + outbox + save_response)
  S-->>M: SagaResult(code, corps, replayed)
```

Les données entrent en JSON, sont enrichies par le Catalogue (nom, prix), persistées dans `orders.*`, et
ressortent en JSON (réponse) et en événements `orders.outbox` publiés par Debezium.

## 6. Démarrage et exécution

Ce dossier n'est pas lancé seul : `make up` (ou `make restart s=orders`) construit l'image et démarre
`uvicorn app.main:app`. En local, hors Docker (base et services joignables requis) :
`cd services/orders-service && DATABASE_URL=... JWT_PUBLIC_KEY_PATH=... uvicorn app.main:app --port 8000`.
Variables : voir le tableau de [../README.md](../README.md), section 6 (`DATABASE_URL`,
`JWT_PUBLIC_KEY_PATH`, `*_URL`, `SVC_*`, `RECONCILE_*`).

## 7. Exemples pratiques

| Pour... | Ouvrir |
|---|---|
| changer le code HTTP renvoyé à un refus de paiement | `services/saga.py`, branche `p.status_code == 402` |
| changer ce qui est transmis à Payments (client, carte) | `services/saga.py`, étape 4 (`json=` de `POST /v1/payments`) |
| changer la recherche de client de la boutique | `services/order_service.py`, `find_customer` |
| ajouter une colonne à la réponse `Order` | contrat, puis `repositories/order_repository.load_order` |
| changer une règle de transition manuelle | `models/order_status.MANUAL_TRANSITIONS` |
| changer la fréquence de réconciliation | variable `ORDERS_RECONCILE_INTERVAL_S` (`core/config.reconcile_interval_s`) |
| modifier la requête GraphQL envoyée au Catalogue | `services/saga.PRODUCTS_QUERY` |

```bash
cd services/orders-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q tests/test_saga.py -k reconcile
```

## 8. Guide de navigation et de maintenance

- Nouvelle route : contrat → régénérer `schemas/contract_models.py` → route dans `routers/` → logique dans
  `services/` → SQL dans `repositories/`.
- Toute écriture métier passe par `repositories/` et écrit son outbox dans la même transaction.
- Nouvel appel distant : passer par un `ResilientClient` (créé dans `clients/service_clients.py`) avec
  `idempotent=True` seulement si une clé d'idempotence le rend sûr.
- Logs : `make logs s=orders` ; Loki `{service="orders"} | json | logger="orders.saga"`.
- Pièges : ne pas éditer `schemas/contract_models.py` (le régénérer depuis le contrat).
- Un 4xx autre que 409 (Inventory) ou 402 (Payments) pendant `run` est traité par `_unexpected` : commande
  `cancelled` (`inventory_unexpected_response`) ou réservation libérée puis `payment_failed`
  (`payment_unexpected_response`), réponse 502 `UNEXPECTED_RESPONSE` figée pour les rejeux.

---

Liens : [README parent (services/orders-service)](../README.md) · [tests](../tests/README.md)
