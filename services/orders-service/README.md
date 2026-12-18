# Service orders (Python / FastAPI)

Orchestrateur de la Saga commande > stock > paiement. Crée et lit les commandes et les clients.

| | |
|---|---|
| Contrat | `contracts/openapi/orders.v1.yaml` |
| Données | PostgreSQL, schéma `orders` (rôle dédié `svc_orders`, DDL `data/databases/postgres/sql/01_orders.sql`) |
| Modèles | `app/schemas/contract_models.py`, généré depuis le contrat (ne pas modifier, la CI le compare octet par octet) |
| Transverse | `libs/python/watchstore_common` (sécurité, logs, télémétrie, résilience, outbox, tâches périodiques) |
| Décisions | ADR-012 (Saga, résilience, réconciliation), ADR-018 (outbox + CDC), ADR-004 (partitionnement) |
| Image | `services/<service>/Dockerfile` (commune à tous les services Python), `watchstore/orders:dev` |

```bash
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
```

---

## 1. Présentation et rôle

Orders est le service **Commandes** de WatchStore. Il a trois responsabilités :

1. **Orchestrer la Saga de création de commande** (`POST /v1/orders`) : il demande le prix au Catalogue
   (GraphQL), crée la commande `pending`, réserve le stock auprès d'Inventory, encaisse auprès de Payments,
   puis confirme la réservation (commande `paid`) ou la libère (compensation, commande `payment_failed`).
   Les appels sont protégés par des clés d'idempotence, des retries, des disjoncteurs et un bulkhead.
2. **Tenir le référentiel des commandes et des clients** : création de clients, liste et détail des
   commandes (onglet Commandes du front), historique des statuts, changements de statut manuels par la
   logistique (préparation, expédition, livraison, annulation).
3. **Réconcilier** : une tâche de fond reprend les commandes restées `pending` (crash, confirmation en
   échec) et les finalise en rejouant les mêmes étapes idempotentes.

Chaque écriture métier ajoute un événement dans la table `orders.outbox` **dans la même transaction** ;
Debezium le publie dans Kafka (`watchstore.orders.v1`, et `watchstore.shipments.v1` pour les expéditions).
Orders ne publie jamais directement dans Kafka et n'importe jamais le code d'un autre service.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  FRONT["Front SolidJS<br/>(onglet Commandes)"] -->|"HTTP /v1/orders<br/>via Traefik :8080"| T["Traefik<br/>rate limit + ForwardAuth"]
  GEN["Générateur de trafic<br/>svc-web"] -->|"POST /v1/customers, /v1/orders"| T
  SHOP["Boutique services/shop-service<br/>svc-web"] -->|"GET/POST /v1/customers, /v1/orders<br/>direct :8000"| O
  T -->|"HTTP :8000"| O["orders<br/>(FastAPI)"]
  CAT["catalog (PHP)"] -->|"GET /v1/order-lines/exists<br/>direct :8000, svc-catalog"| O
  O -->|"POST /v1/auth/token<br/>(jeton svc-orders)"| AUTH["auth"]
  O -->|"GraphQL productsByIds<br/>POST /v1/catalog/graphql"| CAT
  O -->|"POST /v1/reservations<br/>/confirm, /release"| INV["inventory"]
  O -->|"POST /v1/payments<br/>GET /v1/payments?order_id="| PAY["payments"]
  O -->|"SQL asyncpg"| PG[("PostgreSQL<br/>schéma orders + outbox")]
  PG -->|"WAL, Debezium<br/>EventRouter"| K[["Kafka<br/>watchstore.orders.v1<br/>watchstore.shipments.v1"]]
  K --> LAKE["Lake PySpark (raw)"]
  O -.->|"logs JSON (fluentd)"| FB["Fluent Bit > Loki<br/>(audit > Kafka audit.v1)"]
  O -.->|"/metrics"| PROM["Prometheus"]
  O -.->|"traces OTLP"| OTEL["OpenTelemetry > Jaeger"]
```

| Sens | Qui / quoi | Protocole | Détail |
|---|---|---|---|
| Entrant | Front, admin, générateur de trafic (`svc-web`), tests e2e | HTTP via Traefik `:8080` | préfixes `/v1/orders`, `/v1/order-lines`, `/v1/customers` (labels de `compose.yaml`, middleware `api-chain@file`) |
| Entrant | boutique `services/shop-service` (`svc-web`, scope `orders:create`) | HTTP direct `http://orders:8000` | `GET /v1/customers?email=`, `POST /v1/customers`, `POST /v1/orders`, `GET /v1/orders?customer_id=`, `GET /v1/orders/{id}` |
| Entrant | catalog (`svc-catalog`, scope `orders:exists`) | HTTP direct `http://orders:8000` | `GET /v1/order-lines/exists` : refuser la suppression d'un produit déjà commandé |
| Sortant | auth | HTTP `POST /v1/auth/token` | jeton du compte technique `svc-orders` (cache jusqu'à 60 s avant expiration) |
| Sortant | catalog | HTTP GraphQL `POST /v1/catalog/graphql` | `productsByIds` : nom, statut, prix courant |
| Sortant | inventory | HTTP | `POST /v1/reservations`, `POST /v1/reservations/{id}/confirm`, `.../release` |
| Sortant | payments | HTTP | `POST /v1/payments`, `GET /v1/payments?order_id=` (réconciliation) |
| Sortant | PostgreSQL | SQL (asyncpg, pool 2 à 10) | schéma `orders` |
| Sortant (indirect) | Kafka | CDC Debezium sur `orders.outbox` | topics `watchstore.orders.v1`, `watchstore.shipments.v1` |
| Transverse | Fluent Bit, Prometheus, OTel | fluentd, HTTP `/metrics`, OTLP gRPC | logs, métriques, traces |

Les appels internes ne passent **pas** par Traefik : ils vont directement à `http://<service>:8000`.

## 3. Structure détaillée

```
services/orders-service/
├── README.md                 ce document
├── compose.yaml              conteneur orders (inclus par compose.yaml racine)
├── pyproject.toml            métadonnées Python, extras dev, réglages pytest
├── requirements.txt          dépendances d'exécution installées par l'image
├── app/                      code du service (copié dans l'image)
│   ├── __init__.py
│   ├── main.py               POINT D'ENTRÉE : app FastAPI, lifespan, inclusion des routers
│   ├── routers/              endpoints /v1/orders, /v1/order-lines, /v1/customers (controller)
│   ├── schemas/              contract_models.py GÉNÉRÉ depuis contracts/openapi/orders.v1.yaml (dto)
│   ├── services/             Saga + réconciliation, lectures et changements de statut, curseur
│   ├── clients/              ResilientClient vers catalog, inventory, payments
│   ├── repositories/         SQL du schéma orders + outbox, clients
│   ├── models/               machine à états des statuts (entity)
│   ├── core/                 Settings, pool PostgreSQL
│   └── exceptions/           IdempotencyConflict
└── tests/                    tests unitaires sans base ni réseau
    ├── test_list_api.py
    ├── test_saga.py
    └── test_status_api.py
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : construit `watchstore/orders:dev` avec l'image Python commune, variables d'environnement, clé publique JWT montée, labels Traefik et Prometheus, logs vers Fluent Bit. |
| `pyproject.toml` | **Config** : nom du paquet, dépendance editable vers `watchstore_common` (uv), extras dev, `asyncio_mode=auto` et `pythonpath=.` pour pytest. |
| `requirements.txt` | **Config** : `uvicorn[standard]` ; la bibliothèque commune (FastAPI, httpx, asyncpg, PyJWT, OTel, Prometheus) est installée par l'image. |
| `app/` | Code applicatif, voir [app/README.md](app/README.md). |
| `app/main.py` | **Point d'entrée** (`uvicorn app.main:app`) : crée l'application, ouvre le pool et la Saga, lance la tâche de réconciliation (lifespan), inclut les routers. |
| `app/routers/` | Routes HTTP et contrôle des rôles (`require_role`) ; aucune logique métier. |
| `app/services/saga.py` | Saga `OrderSaga.run`, réconciliation `reconcile_pending` / `reconcile`, étapes communes (`_reserve`, `_priced_lines`, `_compensate`, `_finish`, `_replay`). |
| `app/services/order_service.py` | Lectures, recherche et création de client, changement manuel de statut avec journal d'audit. |
| `app/clients/service_clients.py` | Les trois `ResilientClient` et le `ServiceTokenProvider` du compte `svc-orders`. |
| `app/repositories/order_repository.py` | Requêtes SQL des commandes ; écritures outbox. `customer_repository.py` : table `customers`. |
| `app/models/order_status.py` | Machine à états manuelle `MANUAL_TRANSITIONS`, `check_transition`. |
| `app/core/config.py` | `Settings` (pydantic-settings). `database.py` : pool asyncpg. |
| `app/schemas/contract_models.py` | **Généré** (`datamodel-codegen`, voir section 8) : `CreateOrderRequest`, `StatusChangeRequest`, `OrderStatus`... |
| `app/exceptions/errors.py` | `IdempotencyConflict` ; le format d'erreur commun vient de `watchstore_common.errors`. |

Pas de dossier `app/security/` : le JWT et les rôles sont vérifiés par `watchstore_common.security.require_role`, sans code propre au service.
| `tests/` | Tests unitaires, voir [tests/README.md](tests/README.md). |

## 4. Fonctionnement technique et fonctionnel

### 4.1 Routes

| Route | Rôles autorisés (scope pour un compte technique) | Comportement |
|---|---|---|
| `POST /v1/orders` | `admin`, `service_account` (`orders:create`) | Saga ; en-tête `Idempotency-Key` obligatoire (8 à 64 caractères). Codes : 201, 202, 402, 409, 422, 502, 503. |
| `POST /v1/customers` | `admin`, `service_account` (`orders:create`) | Crée un client (email mis en minuscules, pays `FR` par défaut) ; 409 `EMAIL_TAKEN`. |
| `GET /v1/customers?email=` | `admin`, `service_account` (`orders:create`) | Recherche d'un client par e-mail (espaces retirés, minuscules) : `customer_id`, `email`, `first_name`, `last_name`, `country_code`, `created_at` ; 404 `NOT_FOUND`. Sert à la boutique à rattacher les commandes d'un invité ou d'un compte au même client. |
| `GET /v1/orders` | `admin`, `analyst`, `logistics`, `service_account` | Liste : `status`, `customer_id`, `limit` (ramené entre 1 et 100, défaut 20), `from` (défaut : 30 derniers jours ; avec `customer_id`, tout l'historique du client), `cursor`. Tri `created_at` puis `order_id` décroissants ; pagination par clé : `next_cursor` (opaque, base64 de la dernière position lue) à repasser dans `cursor` avec les mêmes filtres, `null` sur la dernière page ; curseur illisible : 422 `INVALID_CURSOR`. |
| `GET /v1/orders/{order_id}` | idem | Commande + `lines` + `history` ; 404 `NOT_FOUND`. |
| `PATCH /v1/orders/{order_id}/status` | `admin`, `logistics` | Changement manuel (machine à états ci-dessous) ; `reason` obligatoire pour `cancelled` (422 `REASON_REQUIRED`). |
| `GET /v1/order-lines/exists?product_id=` | `admin`, `service_account` (`orders:exists`) | `{"ordered": true|false}` (index `idx_lines_product`). |
| `GET /healthz`, `GET /metrics` | aucun | Ajoutés par `watchstore_common.telemetry`. |

Le jeton RS256 est revérifié dans le service avec la clé publique (`require_role`) : 401 si absent ou
invalide, 403 si le rôle ou le scope manque. Erreurs au format `{code, message, trace_id}`.

### 4.2 La Saga de bout en bout (ADR-012)

```mermaid
sequenceDiagram
  autonumber
  participant C as Client (svc-web, admin)
  participant T as Traefik :8080
  participant A as Auth
  participant O as Orders
  participant DB as PostgreSQL (orders)
  participant CAT as Catalog (GraphQL)
  participant I as Inventory
  participant P as Payments
  C->>T: POST /v1/orders + Idempotency-Key + JWT
  T->>A: GET /v1/auth/verify (ForwardAuth)
  A-->>T: 200 (X-User-Sub, X-User-Roles)
  T->>O: POST /v1/orders
  O->>O: require_role (admin | service_account + orders:create)
  O->>DB: SELECT idempotency_keys WHERE idem_key (empreinte SHA-256 du corps)
  alt clé connue, même empreinte, réponse figée
    O-->>C: code et corps d'origine + Idempotent-Replayed: true
  else clé connue, autre corps
    O-->>C: 422 IDEMPOTENCY_KEY_REUSED
  else clé connue, réponse encore NULL
    O-->>C: 409 IDEMPOTENCY_IN_PROGRESS (Retry-After: 2)
  end
  O->>CAT: POST /v1/catalog/graphql productsByIds(ids)
  alt produit absent ou non ACTIVE
    O-->>C: 409 PRODUCT_UNAVAILABLE (rien n'est créé)
  end
  O->>DB: TX : orders pending + order_lines + history + idempotency_keys(202, NULL) + outbox order_created
  O->>I: POST /v1/reservations (Idempotency-Key resa-ORDER_ID)
  alt 409 stock insuffisant
    O->>DB: TX : cancelled (insufficient_stock) + outbox order_cancelled + réponse 409 figée
    O-->>C: 409 INSUFFICIENT_STOCK
  else Inventory injoignable (503 après retries ou disjoncteur ouvert)
    O->>DB: TX : cancelled (inventory_unavailable) + réponse 503 figée
    O-->>C: 503 DEPENDENCY_UNAVAILABLE
  end
  I-->>O: 201 reservation_id (outbox stock_reserved côté inventory)
  O->>P: POST /v1/payments (Idempotency-Key pay-ORDER_ID, montant total, customer_id)
  alt Payments injoignable
    O->>I: POST /v1/reservations/ID/release (compensation)
    O->>DB: TX : payment_failed (payment_unavailable) + outbox order_payment_failed + réponse 503 figée
    O-->>C: 503 DEPENDENCY_UNAVAILABLE
  else 402 refusé (outbox payment_refused côté payments)
    O->>I: POST /v1/reservations/ID/release (outbox stock_released)
    O->>DB: TX : payment_failed (refusal_reason) + outbox order_payment_failed + réponse 402 figée
    O-->>C: 402 + commande
  else 201 capturé (outbox payment_captured côté payments)
    O->>I: POST /v1/reservations/ID/confirm (outbox stock_shipped)
    alt confirm en échec
      O->>DB: attach_ids + réponse 202 figée (commande reste pending)
      O-->>C: 202 + commande pending (la réconciliation finalisera)
    else confirmée
      O->>DB: TX : paid (payment_captured) + outbox order_paid + réponse 201 figée
      O-->>C: 201 + commande paid
    end
  end
```

Étapes et code correspondant (`app/services/saga.py`, `OrderSaga.run`) :

| Étape | Code | Effet | En cas d'échec |
|---|---|---|---|
| 0. Rejeu | `_replay` | Empreinte `sha256(req.model_dump_json())` comparée à `idempotency_keys.request_hash`. | 422 `IDEMPOTENCY_KEY_REUSED` ; 409 `IDEMPOTENCY_IN_PROGRESS` si `response_body` est `NULL`. |
| 1. Prix | `_priced_lines` | Requête GraphQL `PRODUCTS_QUERY` ; nom et prix **copiés** dans les lignes (le catalogue peut changer ensuite). | 409 `PRODUCT_UNAVAILABLE` si produit absent ou pas `ACTIVE` ; 503 si le catalogue ne répond pas. Aucune commande créée, la clé n'est pas enregistrée : un nouvel essai avec la même clé rejoue tout. |
| 2. Commande `pending` | `repo.create_pending_order` | Une transaction : `orders`, `idempotency_keys` (`response_code=202`, corps `NULL` = en cours), `order_lines`, `order_status_history`, outbox `order_created`. | Requête concurrente avec la même clé : violation de `idempotency_keys_pkey` → `IdempotencyConflict` → rejeu ou 409 `IDEMPOTENCY_IN_PROGRESS`. |
| 3. Réservation | `_reserve` | `POST /v1/reservations` avec `Idempotency-Key: resa-<order_id>` ; Inventory réserve tout ou rien. | 409 → `cancelled` / `insufficient_stock` (réponse 409 figée) ; `ApiError` (503) → `cancelled` / `inventory_unavailable`. |
| 3 bis. Réponse inattendue du Stock | `_unexpected` | 4xx autre que 409 (403 de scope, 422...) : aucune réservation n'a été faite. | `cancelled` / `inventory_unexpected_response`, réponse **502** `UNEXPECTED_RESPONSE` figée. |
| 4. Paiement | `payments.request("POST", "/v1/payments")` | `Idempotency-Key: pay-<order_id>`, corps `{order_id, amount_cents, customer_id}` + le bloc `payment` sans ses champs vides (`method`, `card_last4`, `card_fingerprint`, `stripe_payment_method`) : Payments s'en sert pour Stripe et pour la détection de fraude par client. | `ApiError` → compensation, raison `payment_unavailable`, code 503. 4xx autre que 402 (403, 422 `VALIDATION_FAILED`...) : rien n'est débité → compensation, raison `payment_unexpected_response`, réponse **502** `UNEXPECTED_RESPONSE` figée. |
| 5b. Refus | `_compensate` | `POST .../release`, puis `payment_failed` avec la `refusal_reason` (`CARD_DECLINED_TEST`, `AMOUNT_OVER_LIMIT`), réponse **402** avec la commande. | Libération en échec : log `compensation_deferred` ; la réservation expirera (TTL 15 min) et Inventory la libérera seul. |
| 5a. Payé | `inventory.request(".../confirm")` puis `_finish("paid")` | Statut `paid`, `reservation_id` et `payment_id` mémorisés, réponse **201**. | Confirmation en échec : log `confirm_deferred`, `attach_ids`, réponse **202** figée ; la réconciliation finalisera. |

`_finish` appelle `repo.transition(..., only_from=("pending",))` : la finalisation n'a lieu **que depuis
`pending`**. Si la réconciliation a déjà finalisé la commande, `transition` renvoie `None` et `_result`
renvoie la réponse figée à la place.

### 4.3 Idempotence (quatre verrous complémentaires)

| Niveau | Où | Clé | Effet |
|---|---|---|---|
| API publique | `orders.idempotency_keys` | `Idempotency-Key` du client + empreinte du corps | Même clé + même corps : **même code et même corps** (201, 202, 402, 409, 502, 503), en-tête `Idempotent-Replayed: true`. La réponse est figée par `save_response` dans la même transaction que le changement de statut. |
| Réservation | `inventory.reservations.idem_key` (UNIQUE) | `resa-<order_id>` | Rejouer la réservation renvoie la réservation existante (200). |
| Paiement | `payments.payments.idem_key` (UNIQUE) | `pay-<order_id>` | Rejouer le paiement renvoie le même paiement (200, ou 402 s'il était refusé) : jamais de double encaissement. |
| Fin de Saga | `repo.transition(only_from=("pending",))` + `confirm`/`release` idempotents côté Inventory | statut courant sous `FOR UPDATE` | Une Saga lente et la réconciliation ne finalisent jamais deux fois. |

C'est ce qui autorise `ResilientClient` à **réessayer** tous les appels de la Saga (`idempotent=True`).

### 4.4 Retries, timeouts, disjoncteurs, bulkhead

Un `ResilientClient` par service appelé (`catalog`, `inventory`, `payments`), créé dans le `lifespan` de
`clients/service_clients.py` (`libs/python/watchstore_common/src/watchstore_common/resilience.py`) :

| Mécanisme | Réglage (`app/core/config.py`) | Détail |
|---|---|---|
| Timeout | `connect_timeout_s=0.5`, `read_timeout_s=2.0` | `httpx.Timeout(2.0, connect=0.5)` |
| Retry | `max_retries=2` (3 tentatives) | seulement si l'appel est déclaré idempotent ; sur erreur réseau ou 5xx uniquement ; attente `min(2^n × 0,1 s, 2 s) × (0,5 à 1,5)` (exponentielle + gigue). Un 4xx (402, 409) est rendu tel quel. |
| Disjoncteur | `breaker_failure_threshold=5`, `breaker_reset_timeout_s=15` | chaque tentative en échec compte ; après 5 échecs consécutifs, état **ouvert** : réponse immédiate 503 `DEPENDENCY_UNAVAILABLE` avec `Retry-After: 15`. Après 15 s, l'appel suivant passe en **demi-ouvert** ; un succès referme, un échec rouvre. État en mémoire du processus. |
| Bulkhead | `bulkhead_max_concurrency=20` | sémaphore : 20 appels simultanés au plus par service appelé. |
| Jeton | `ServiceTokenProvider` | `Authorization: Bearer <jeton svc-orders>` ajouté à chaque appel. |

Métriques Prometheus : `circuit_breaker_state{target}` (0 fermé, 1 demi-ouvert, 2 ouvert),
`outbound_calls_total{target,outcome}` (`ok`, `error`, `short_circuited`).

### 4.5 Outbox (ADR-018)

`repository._outbox` → `watchstore_common.events.write_outbox` insère dans `orders.outbox` l'**enveloppe
complète** (`event_id`, `event_type`, `event_time`, `source="orders-service"`, `schema_version=1`,
`trace_id`, `payload`) dans la même transaction que l'écriture métier. Debezium (`watchstore-postgres-outbox`,
EventRouter) publie dans `watchstore.<aggregate_type>.v1`, clé Kafka = `aggregate_id` (= `order_id`).

| `event_type` | Écrit par | Topic | `payload` |
|---|---|---|---|
| `order_created` | `create_pending_order` | `watchstore.orders.v1` | `order_id`, `customer_id`, `total_cents`, `lines[]` (`product_id`, `quantity`, `unit_price_cents`), `created_at` |
| `order_paid`, `order_payment_failed`, `order_cancelled` | `transition` (Saga, réconciliation) | `watchstore.orders.v1` | `order_id`, `status`, `reason` |
| `order_status_changed` | `change_status` (manuel) | `watchstore.orders.v1` | `order_id`, `status`, `from_status`, `reason`, `changed_by` |
| `order_cancelled` (manuel) | `change_status` | `watchstore.orders.v1` | idem + `refund_required`, `payment_id`, `total_cents` |
| `shipment_created` | `change_status` vers `shipped` | `watchstore.shipments.v1` (`aggregate_type="shipments"`) | `order_id`, `order_ref`, `customer_id`, `reservation_id`, `destination_country`, `lines[]`, `shipped_by` |

### 4.6 Réconciliation (tâche de fond `orders_reconcile`)

Lancée par `start_periodic` toutes les `RECONCILE_INTERVAL_S` secondes (60 par défaut, 0 = désactivée,
premier passage décalé aléatoirement). `reconcile_pending` prend le verrou consultatif PostgreSQL
`0x57410001` (`pg_try_advisory_lock`) : un seul réplica réconcilie à la fois. Il lit au plus
`RECONCILE_BATCH_SIZE` commandes `pending` plus vieilles que `RECONCILE_PENDING_AFTER_S` (120 s) et appelle
`reconcile(order_id)` pour chacune ; une erreur sur une commande n'arrête pas les suivantes.

```mermaid
flowchart TD
  S["commande pending > 120 s"] --> GP["GET /v1/payments?order_id="]
  GP --> R["rejeu POST /v1/reservations<br/>(même clé resa-ID)"]
  R --> Q{"paiement captured ?"}
  Q -- oui --> CF["rejeu POST .../confirm"]
  CF --> QC{"status confirmed ?"}
  QC -- oui --> PAID["paid (reconciled_payment_captured), réponse 201 figée"]
  QC -- "non (expired, released)" --> REF["cancelled (reservation_lost_refund_required)<br/>log audit refund_required, réponse 409 RESERVATION_EXPIRED"]
  Q -- non --> QR{"réservation obtenue ?"}
  QR -- "non (409)" --> CAN["cancelled (insufficient_stock), 409"]
  QR -- oui --> QF{"paiement refused ?"}
  QF -- oui --> PF["release + payment_failed (refusal_reason), 402"]
  QF -- "non (aucun paiement)" --> PM["release + payment_failed (payment_missing), 503"]
```

Toute réponse inattendue d'un service (`_expect`, ex. 403 de scope, 404) lève 502 `UNEXPECTED_RESPONSE` :
rien n'est conclu, nouvel essai au passage suivant. Côté Inventory, une tâche symétrique libère les
réservations `active` dont `expires_at` (15 min) est dépassé.

### 4.7 Statuts et changements manuels

```mermaid
flowchart LR
  pending -->|"Saga : payé"| paid
  pending -->|"Saga : refus / paiement absent"| payment_failed
  pending -->|"Saga : stock insuffisant / Stock injoignable"| cancelled
  paid -->|manuel| preparing
  paid -->|"manuel + motif"| cancelled
  preparing -->|manuel| shipped
  preparing -->|"manuel + motif"| cancelled
  shipped -->|manuel| delivered
```

`pending`, `paid` et `payment_failed` ne sont posés que par la Saga ou la réconciliation.
`MANUAL_TRANSITIONS` (`models/order_status.py`) régit le `PATCH` : transition interdite → 409
`INVALID_STATUS_TRANSITION` (et log d'audit `order_status_change_refused`). Une annulation après paiement
produit `refund_required: true` dans l'événement `order_cancelled` : il n'existe **pas d'API de
remboursement**, le traitement est manuel.

### 4.8 Données (schéma `orders`)

| Table | Contenu | Particularités |
|---|---|---|
| `customers` | clients | `email` UNIQUE avec contrôle de format, `country_code` défaut `FR` |
| `orders` | commandes | partitionnée par mois sur `created_at`, PK `(order_id, created_at)`, `order_ref` `WS-AAAA-NNNNNN`, enum `order_status`, `reservation_id` et `payment_id` sans clé étrangère (autres services) |
| `order_lines` | lignes | partitionnée, `quantity` 1 à 10, `line_total_cents` calculée |
| `order_status_history` | historique des statuts | alimente `history` dans `GET /v1/orders/{id}` |
| `idempotency_keys` | clés d'idempotence | `response_body NULL` = traitement en cours |
| `outbox` | événements à publier | lue par Debezium, purgée après 7 jours (`purge_outbox()`, cron) |

### Livraisons et livreurs

La commande porte son adresse de livraison (`ship_address`, `ship_postal_code`, `ship_city`, saisie au paiement de la
boutique). **Expédier, c'est confier la commande à un livreur ; seul le livreur la marque livrée**, avec le code que le
client lui donne :

```mermaid
stateDiagram-v2
  [*] --> paid
  paid --> preparing: logistique (PATCH status)
  paid --> shipped: POST /v1/deliveries (logistique)
  preparing --> shipped: POST /v1/deliveries (logistique)
  shipped --> delivered: POST /v1/deliveries/{id}/confirm (livreur + code client)
  shipped --> shipped: échec ou 5 codes faux, puis réattribution
```

| Étape | Qui | Route | Effet |
|---|---|---|---|
| Enregistrer un livreur | logistique, admin | `POST /v1/admin/users` (Auth, `roles: [courier]`) puis `POST /v1/couriers` | compte de connexion + profil (nom, téléphone, zone) |
| Confier | logistique, admin | `POST /v1/deliveries {order_id, courier_id}` | livraison `assigned`, code à 4 chiffres tiré au hasard, commande `shipped` (+ `shipment_created`) |
| Tournée | livreur | `GET /v1/deliveries/mine` | adresse, téléphone, articles ; jamais le code |
| Valider | livreur | `POST /v1/deliveries/{id}/confirm {code, recipient_name}` | code juste : livraison et commande `delivered` ; faux : 422 `WRONG_CODE` ; 5e faux : 423, livraison `locked` |
| Échec | livreur | `POST /v1/deliveries/{id}/fail {reason}` | livraison `failed` ; la logistique réattribue (nouveau code) |
| Suivi client | boutique (compte technique) | `GET /v1/orders/{id}` | `delivery` avec le `code`, seulement pour `service_account` |

Code : `routers/deliveries.py`, `services/delivery_service.py`, `repositories/delivery_repository.py` ; tables
`couriers` et `deliveries` (`data/databases/postgres/sql/13_deliveries.sql`) ; tests `tests/test_deliveries.py`.
`PATCH /v1/orders/{id}/status` n'accepte plus `shipped` ni `delivered` (409 avec un message qui renvoie aux livraisons).

## 5. Flux de données et interactions

1. **Entrée** : le JSON de `POST /v1/orders` est validé par `CreateOrderRequest` (généré du contrat :
   `product_id` au format `WS-NNNNNN`, `quantity` 1 à 10, 1 à 20 lignes, `method` `card|paypal|transfer`,
   `card_last4` 4 chiffres, `card_fingerprint` 64 caractères hexadécimaux, `stripe_payment_method` `pm_...`).
2. **Enrichissement** : `saga._priced_lines` interroge le Catalogue (MongoDB derrière GraphQL) et calcule
   `total_cents`.
3. **Persistance** : `repository.create_pending_order` écrit la commande et l'événement `order_created`.
4. **Appels distants** : Inventory (réservation, confirmation ou libération) et Payments (encaissement),
   chacun écrivant ses propres événements outbox (`stock_*`, `payment_*`).
5. **Finalisation** : `repository.transition` change le statut, écrit l'historique, l'outbox et fige la
   réponse.
6. **Restitution** : réponse HTTP au client ; en aval, Debezium → Kafka → Spark Structured Streaming (`kpi_realtime`,
   `OrderPeakJob` lisent surtout `watchstore.payments.v1`) et lake PySpark (zone raw puis staging,
   curated) ; le Dashboard lit les agrégats `analytics` et pousse les alertes en SSE au front.

```mermaid
flowchart LR
  REQ["JSON CreateOrderRequest"] --> M["main.create_order"]
  M --> SG["saga.OrderSaga.run"]
  SG --> RP["repository.*"]
  RP --> T1[("orders.orders / order_lines<br/>order_status_history / idempotency_keys")]
  RP --> OB[("orders.outbox")]
  SG -->|HTTP| EXT["catalog / inventory / payments"]
  OB -->|Debezium| K[["watchstore.orders.v1"]]
  K --> FL["Spark Streaming"] & LK["Lake"]
  M --> RESP["Réponse JSON (code figé)"]
```

## 6. Démarrage et exécution

Prérequis : `.env` créé par `make init` (secrets et clés JWT dans `secrets/`), PostgreSQL initialisé
(schéma et rôle `svc_orders` créés par `data/databases/postgres/init/00_roles_and_schemas.sh` puis `01_orders.sql`).
À l'exécution : `auth`, `catalog`, `inventory`, `payments`. Pour voir les événements : profil `stream`.

```bash
make up                                  # socle : orders démarre avec les 6 autres services
make up-stream                           # + Kafka, Debezium, Spark Structured Streaming (outbox publiée)
make restart s=orders                    # reconstruire et relancer après modification du code
make logs s=orders                       # suivre les logs
docker compose ps orders                 # état et healthcheck (/healthz)
```

Tests unitaires (sans base ni réseau) :

```bash
cd services/orders-service
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
make test                                # depuis la racine : auth, orders, payments, logs + contrats
make test-e2e                            # pile démarrée : 401, 403, Saga 201 et 402, idempotence
```

| Variable (conteneur) | Rôle | Défaut / source |
|---|---|---|
| `SERVICE_NAME` | nom dans les logs et traces | `orders` |
| `LOG_LEVEL` | niveau de log | `${LOG_LEVEL}` = `INFO` |
| `TZ` | fuseau | `${TZ}` = `Europe/Paris` |
| `DATABASE_URL` | connexion PostgreSQL | `postgresql://svc_orders:${ORDERS_DB_PWD}@postgres:5432/${POSTGRES_DB}` (`watchstore`) |
| `JWT_PUBLIC_KEY_PATH` | clé publique RS256 | `/run/secrets/jwt_public.pem` (montée depuis `secrets/`) |
| `OTLP_ENDPOINT` | collecteur de traces | `otel-collector:4317` |
| `AUTH_URL` | Auth (jeton technique) | `http://auth:8000` |
| `SVC_CLIENT_ID` | compte technique | `svc-orders` |
| `SVC_API_KEY` | clé du compte technique | `${SVC_ORDERS_API_KEY}` (générée par `make init`) |
| `CATALOG_URL`, `INVENTORY_URL`, `PAYMENTS_URL` | services appelés par la Saga | `http://catalog:8000`, `http://inventory:8000`, `http://payments:8000` |
| `RECONCILE_INTERVAL_S` | intervalle de la réconciliation (0 = désactivée) | `${ORDERS_RECONCILE_INTERVAL_S:-60}` |
| `RECONCILE_PENDING_AFTER_S` | âge minimal d'une commande `pending` reprise | `${ORDERS_RECONCILE_PENDING_AFTER_S:-120}` |
| `RECONCILE_BATCH_SIZE` | commandes par passage | `${ORDERS_RECONCILE_BATCH_SIZE:-50}` |
| `CONNECT_TIMEOUT_S`, `READ_TIMEOUT_S`, `MAX_RETRIES`, `BREAKER_FAILURE_THRESHOLD`, `BREAKER_RESET_TIMEOUT_S`, `BULKHEAD_MAX_CONCURRENCY` | résilience (non posées par le compose : valeurs du code) | `0.5`, `2.0`, `2`, `5`, `15.0`, `20` |

## 7. Exemples pratiques

Obtenir un jeton technique `svc-web` (scope `orders:create`), comme le générateur de trafic :

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/token -H 'Content-Type: application/json' \
  -d "{\"client_id\":\"svc-web\",\"api_key\":\"$(grep ^SVC_WEB_API_KEY .env | cut -d= -f2)\"}" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

Créer un client puis une commande payée :

```bash
curl -s -X POST http://localhost:8080/v1/customers -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"email":"lea.martin@example.com","first_name":"Léa","last_name":"Martin"}'
# {"customer_id":"3f0c..."}

curl -i -X POST http://localhost:8080/v1/orders -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-0001-abcdef' \
  -d '{"customer_id":"3f0c...","lines":[{"product_id":"WS-000002","quantity":1}],
       "payment":{"method":"card","card_last4":"4242"}}'
# HTTP/1.1 201  {"order_id":"...","order_ref":"WS-2026-000123","status":"paid","lines":[...],"history":[...]}
```

Scénarios courants :

| Scénario | Requête | Réponse attendue |
|---|---|---|
| Rejeu de la même requête | même `Idempotency-Key`, même corps | même code et même corps + `Idempotent-Replayed: true` |
| Clé réutilisée avec un autre corps | même clé, autre `card_last4` | 422 `IDEMPOTENCY_KEY_REUSED` |
| Paiement refusé (compensation) | `"card_last4":"0000"` | 402, `status: payment_failed`, stock inchangé (`make demo-refus`) |
| Montant trop élevé | total > `PAYMENT_LIMIT_CENTS` (500 000) | 402, raison `AMOUNT_OVER_LIMIT` |
| Rupture | quantité supérieure au disponible | 409 `INSUFFICIENT_STOCK`, commande `cancelled` |
| Produit inconnu | `WS-999999` | 409 `PRODUCT_UNAVAILABLE`, aucune commande |
| Stock arrêté | `make chaos-stock` pendant `make demo` | 503 `DEPENDENCY_UNAVAILABLE`, puis disjoncteur ouvert (`circuit_breaker_state{target="inventory"}=2`) |

Faire avancer une commande (jeton utilisateur `logistics`, obtenu par `POST /v1/auth/login`) :

```bash
curl -X PATCH http://localhost:8080/v1/orders/<order_id>/status -H "Authorization: Bearer $TOKEN_LOGISTICS" \
  -H 'Content-Type: application/json' -d '{"to_status":"preparing"}'
curl -X PATCH ... -d '{"to_status":"cancelled","reason":"client injoignable"}'   # motif obligatoire
```

SQL (pgAdmin `http://localhost:5050` ou `docker compose exec postgres psql -U postgres -d watchstore`) :

```sql
SELECT status, count(*) FROM orders.orders GROUP BY status;
SELECT idem_key, response_code, order_id FROM orders.idempotency_keys ORDER BY created_at DESC LIMIT 5;
SELECT from_status, to_status, reason, changed_at FROM orders.order_status_history WHERE order_id = '<id>' ORDER BY id;
SELECT event_type, created_at FROM orders.outbox ORDER BY created_at DESC LIMIT 10;
```

| Pour... | Ouvrir |
|---|---|
| comprendre l'enchaînement de la Saga | `app/services/saga.py` (`run`) |
| une requête SQL ou un événement outbox | `app/repositories/order_repository.py` |
| un rôle ou un scope de route | `app/routers/` (`require_role`) |
| un réglage de timeout, retry, disjoncteur | `app/core/config.py` puis `libs/python/.../resilience.py` |
| le format d'une requête / réponse | `contracts/openapi/orders.v1.yaml` |

## 8. Guide de navigation et de maintenance

- **Ajouter une route** : contrat d'abord (`contracts/openapi/orders.v1.yaml`), régénérer
  `app/schemas/contract_models.py`, puis route dans `routers/`, logique dans `services/` et SQL dans `repositories/`. Nouveau préfixe d'URL :
  ajouter le `PathPrefix` dans le label Traefik de `compose.yaml`.
- **Régénérer les modèles** (même commande que la CI, `.github/workflows/ci.yml`) :
  `datamodel-codegen --input contracts/openapi/orders.v1.yaml --input-file-type openapi --output app/schemas/contract_models.py --output-model-type pydantic_v2.BaseModel --target-python-version 3.12 --use-annotated --custom-file-header "# Généré depuis contracts/openapi/orders.v1.yaml par 'make gen'. Ne pas modifier à la main."`
- **Ajouter une étape à la Saga** : `services/saga.py` ; chaque appel distant doit être idempotent (clé dérivée de
  `order_id`) et avoir sa compensation ; finaliser uniquement via `_finish` (garde `only_from=("pending",)`)
  ; rejouer l'étape dans `reconcile`.
- **Nouvel événement** : `repository._outbox` (même transaction) ; nouveau topic : `aggregate_type` +
  ligne dans `data/kafka/topics/topics.txt`.
- **Changer la machine à états manuelle** : `MANUAL_TRANSITIONS` (`models/order_status.py`), enum `ToStatus` du
  contrat, et les tests paramétrés de `tests/test_saga.py`.
- **Logs** : `make logs s=orders` ou `docker compose logs orders` ; Grafana (Loki)
  `{service="orders"} | json | msg="saga_step"`. Événements utiles : `saga_step`, `confirm_deferred`,
  `compensation_deferred`, `order_reconciled`, `order_reconcile_failed`, `refund_required` (audit),
  `order_status_changed` / `order_status_change_refused` (audit), `orders_reconcile_failed`.
- **Métriques** : `circuit_breaker_state`, `outbound_calls_total`, `http_requests_total` (Prometheus
  `http://localhost:9090`, tableau Grafana « Santé »). Traces : Jaeger `http://localhost:16686`.

Erreurs fréquentes et pièges :

| Symptôme | Cause / piste |
|---|---|
| 409 `INSUFFICIENT_STOCK` en continu pendant `make demo` | stock vidé par le générateur : réapprovisionner avec `PUT /v1/inventory/{id}` (voir `docs/FLUX.md`, section 15) |
| 503 `DEPENDENCY_UNAVAILABLE` immédiat | disjoncteur ouvert (5 tentatives en échec, chaque retry compte) : attendre 15 s après le retour du service |
| 409 `IDEMPOTENCY_IN_PROGRESS` | la première requête avec cette clé n'a pas fini ; réessayer après `Retry-After: 2` |
| commande bloquée en `pending` | réconciliation désactivée (`ORDERS_RECONCILE_INTERVAL_S=0`) ou passages en échec (`order_reconcile_failed`, ex. 502 `UNEXPECTED_RESPONSE` sur un 403 de scope) |
| 500 au lieu de 503 si Auth est arrêté | `ServiceTokenProvider` lève une erreur httpx hors `ApiError` |
| `contract_models.py` modifié à la main | la CI échoue (`diff -q`) : régénérer depuis le contrat (commande de la section 8) |
| 422 `INVALID_CURSOR` sur `GET /v1/orders` | curseur tronqué ou fabriqué à la main : repartir sans `cursor` |
| 502 `UNEXPECTED_RESPONSE` sur `POST /v1/orders` | Inventory ou Payments a répondu un 4xx imprévu (souvent 403 : scope manquant pour `svc-orders`) ; commande `cancelled` ou `payment_failed`, rien n'est débité |

---

Liens : [README racine](../../README.md) · [services/](../README.md) · [app/](app/README.md) · [tests/](tests/README.md) ·
[docs/FLUX.md](../../docs/FLUX.md) (sections 4 à 7)
