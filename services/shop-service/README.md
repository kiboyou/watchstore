# Service shop (Python / FastAPI) : API de la boutique en ligne

Créé par `make new-service` (modèle `scripts/templates/python`), puis écrit à la main. API publique **du navigateur**
pour le site marchand [`ui/storefront/`](../../ui/storefront/README.md) : catalogue, comptes clients facultatifs, commande,
paiement et suivi. Le navigateur ne parle qu'à ce service (sous `/api`, via le Nginx du storefront) ; c'est lui qui
appelle les API internes de la plateforme avec le compte technique `svc-web`, dont la clé reste côté serveur.

| | |
|---|---|
| Contrat | [`contracts/openapi/shop.v1.yaml`](../../contracts/openapi/shop.v1.yaml) (serveur `http://localhost:8090/api`, modèles générés `app/schemas/contract_models.py`) |
| Données | PostgreSQL, schéma `shop` (rôle `svc_shop`) : tables `accounts`, `sessions` |
| Exposition | `/api/...` relayé par `storefront` (port `STOREFRONT_PORT`, 8090) ; **pas de route Traefik** |
| Compte technique | `svc-web` (scopes `orders:create`, `fraud:read`), clé `SVC_WEB_API_KEY` |
| Transverse | `libs/python/watchstore_common` (app_factory, erreurs, logs, `ResilientClient`, `ServiceTokenProvider`) |

## 1. Présentation et rôle

Le service shop est la **façade marchande** de WatchStore. Il ne possède ni catalogue, ni stock, ni commande : il
orchestre les services existants pour un visiteur anonyme ou un client connecté.

- **Catalogue** : liste et fiche produit lues en GraphQL au service Catalog (produits `ACTIVE` seulement), disponibilité
  lue à Inventory (somme du disponible des trois entrepôts).
- **Commande** : en invité (e-mail seul) ou avec un compte ; le client Orders est retrouvé ou créé **par son e-mail**,
  donc un compte créé plus tard retrouve tout l'historique. La Saga d'Orders fait prix, réservation et paiement.
- **Paiement jamais rejoué** : la clé d'idempotence vient du navigateur (une par tentative) ; un double clic ou un
  rechargement renvoie la même commande, sans second débit (Orders et Payments respectent la clé).
- **Fraude** : avant de payer, l'état du client est lu au Dashboard (alertes du job Spark `fraud_detection`) ; un client
  bloqué est refusé (403) sans appel à la Saga. S'y ajoute une limite de débit par adresse IP et par e-mail.
- **Comptes clients facultatifs**, séparés des comptes de la console (schéma `auth`) : mot de passe scrypt, session
  opaque en cookie HttpOnly `ws_session`. Un client n'obtient jamais de JWT de la plateforme.
- **Mode de paiement** : `GET /api/config` indique au navigateur s'il doit afficher le champ carte Stripe (clé publique
  de test `STRIPE_PUBLISHABLE_KEY`) ou le formulaire simulé.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  NAV["Navigateur<br/>(boutique SolidJS)"] -->|"HTTP /api/... (cookie ws_session)"| NG["storefront (Nginx)<br/>:8090"]
  NG -->|"proxy_pass http://shop:8000"| SHOP["shop :8000"]
  SHOP -->|"SQL (svc_shop)"| PG[("PostgreSQL<br/>schéma shop")]
  SHOP -->|"POST /v1/auth/token (svc-web)"| AUTH["auth"]
  SHOP -->|"GraphQL products, productsByIds"| CAT["catalog"]
  SHOP -->|"GET /v1/inventory/{id}"| INV["inventory"]
  SHOP -->|"GET/POST /v1/customers, POST/GET /v1/orders"| ORD["orders (Saga)"]
  SHOP -->|"GET /v1/fraud/customers/{id}"| DASH["dashboard"]
  ORD --> PAY["payments<br/>(simulation ou Stripe test)"]
  PAY -.->|"outbox -> Debezium -> watchstore.payments.v1"| FL["Spark fraud_detection"]
  FL -.->|"analytics.alerts"| DASH
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Navigateur via le Nginx de `storefront` (`location /api/`, en-tête `X-Real-IP`) | HTTP JSON, cookie |
| Sortant | Auth `POST /v1/auth/token` (jeton court de `svc-web`, mis en cache) | HTTP direct `http://auth:8000` |
| Sortant | Catalog `POST /v1/catalog/graphql` | GraphQL sur HTTP |
| Sortant | Inventory `GET /v1/inventory/{product_id}` | HTTP + JWT de service |
| Sortant | Orders `GET /v1/customers?email=`, `POST /v1/customers`, `POST /v1/orders`, `GET /v1/orders?customer_id=`, `GET /v1/orders/{id}` | HTTP + JWT de service |
| Sortant | Dashboard `GET /v1/fraud/customers/{customer_id}` (route interne, non publiée par Traefik) | HTTP + JWT de service |
| Sortant | PostgreSQL schéma `shop` | SQL (asyncpg) |
| Sortant | Logs vers Fluent Bit, traces vers otel-collector, `/metrics` collecté par Prometheus | JSON, OTLP, HTTP |

Le service ne produit aucun événement Kafka et n'est appelé par aucun autre service. Son influence sur le temps réel
est indirecte : les paiements que déclenchent ses commandes portent `customer_id` et `card_fingerprint`, que lit la
détection de fraude.

## 3. Structure détaillée

```
services/shop-service/
├── README.md
├── compose.yaml
├── pyproject.toml
├── requirements.txt
├── app/
│   ├── __init__.py
│   ├── main.py              point d'entrée : application FastAPI, lifespan, inclusion des routers
│   ├── routers/             routes /api : catalog.py, account.py, checkout.py
│   ├── schemas/             entrées Pydantic (account.py, checkout.py) et contract_models.py GÉNÉRÉ (non importé)
│   ├── services/            règles métier : catalogue, comptes clients, commande et suivi
│   ├── clients/             Catalog (GraphQL), Inventory, Orders, Dashboard (ResilientClient, compte svc-web)
│   ├── repositories/        account_repository.py : SQL des tables shop.accounts et shop.sessions
│   ├── security/            passwords.py (scrypt, empreinte de session), rate_limit.py (limite de débit)
│   └── core/                config.py : variables d'environnement
└── tests/
    └── test_shop.py         règles métier avec des doubles des services internes
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : image `services/shop-service/Dockerfile` (`SERVICE_DIR=services/shop-service`), `DATABASE_URL` (`svc_shop`, `SHOP_DB_PWD`), `SVC_API_KEY` (= `SVC_WEB_API_KEY`), `STRIPE_PUBLISHABLE_KEY`, clé publique JWT montée, labels Prometheus ; dépend de `fluent-bit`, `orders` (démarré) et `postgres` (healthy). Aucun label Traefik, aucun port publié. |
| `pyproject.toml` | **Config** de développement et pytest (non utilisé par l'image). |
| `requirements.txt` | Dépendances du modèle Python + `email-validator` (type `EmailStr`). |
| `app/` | Code (voir [app/README.md](app/README.md)) ; **point d'entrée** `app/main.py`. |
| `app/schemas/contract_models.py` | **Généré** (`make gen`), comparé en CI, non importé. Ne pas modifier. |
| `tests/` | Tests unitaires (voir [tests/README.md](tests/README.md)), lancés par `make test` et la CI. |

Dossiers non créés : `models/` (tables décrites en SQL dans `data/databases/postgres/sql/11_shop.sql`, lignes asyncpg manipulées telles quelles), `exceptions/` (seul le format commun `ApiError` de `watchstore_common.errors` est utilisé).

Tables (créées par `data/databases/postgres/sql/11_shop.sql` sur une base neuve, ou par la migration
`data/databases/postgres/migrations/2026-11-03_shop_fraude.sql`) :

| Table | Colonnes clés | Rôle |
|---|---|---|
| `shop.accounts` | `account_id`, `email` (unique, en minuscules), `password_hash` (scrypt), `first_name`, `last_name` | Comptes clients facultatifs |
| `shop.sessions` | `token_hash` (SHA-256 du jeton), `account_id`, `expires_at` | Sessions ; le jeton en clair n'est que dans le cookie |


## 4. Fonctionnement technique et fonctionnel

| Route | Entrée | Appelle | Renvoie |
|---|---|---|---|
| `GET /api/config` | | | `{stripe_publishable_key, payment_provider: "stripe" \| "simulation"}` |
| `GET /api/products` | `category`, `search` (80 caractères), `sort` (`nouveautes`, `prix-croissant`, `prix-decroissant`, `nom`) | Catalog `products(first: 100)`, filtre `status: ACTIVE` | `{items, total}` |
| `GET /api/products/{id}` | | Catalog `productsByIds`, Inventory | produit + `available` ; 404 `NOT_FOUND` si inactif |
| `POST /api/account/register` | e-mail, mot de passe (10 à 200), prénom, nom | `shop.accounts`, `shop.sessions` | 201 + cookie ; 409 `EMAIL_TAKEN` |
| `POST /api/account/login` | e-mail, mot de passe | idem | profil + cookie ; 401 `BAD_CREDENTIALS` |
| `POST /api/account/logout` | cookie | `DELETE` de la session | 204, cookie effacé |
| `GET /api/account/me` | cookie | `shop.sessions` | profil ; 401 `NOT_SIGNED_IN` |
| `GET /api/account/orders` | cookie | Orders (client par e-mail, puis `GET /v1/orders?customer_id=&limit=100` page par page via `next_cursor`, 5 000 au plus) | `{items: [order_id, order_ref, status, total_cents, currency, created_at]}` |
| `POST /api/checkout` | `checkout_id` (UUID), coordonnées, `lines` (1 à 20, `WS-000000`, quantité 1 à 10), `payment` | Orders (client), Dashboard (fraude), Orders `POST /v1/orders` | 201 (ou 202) `{order_id, order_ref, status, total_cents}` |
| `GET /api/orders/lookup` | `email`, `ref` | Orders | `order_ref, status, total_cents, currency, created_at, lines, history` ; 404 sinon |

Mécanismes :

- **Jeton de service** : `ServiceTokenProvider(AUTH_URL, "svc-web", SVC_API_KEY)` ; chaque `ResilientClient`
  (orders, catalog, inventory, dashboard) ajoute ce jeton. Réglages communs : connexion 0,5 s, lecture 8 s, 1 retry
  (appels idempotents seulement), disjoncteur ouvert après 5 échecs pendant 15 s, 40 appels simultanés au plus.
  Un disjoncteur ouvert renvoie 503 `DEPENDENCY_UNAVAILABLE`.
- **Rattachement par e-mail** (`find_customer`, `customer_for`) : `GET /v1/customers?email=` puis, si 404,
  `POST /v1/customers` ; un 409 (création concurrente) relit le client.
- **Contrôle de fraude** (`checkout`) : `GET /v1/fraud/customers/{cid}` ; si `blocked` (au moins une alerte `fraud_*`
  critique depuis `FRAUD_BLOCK_MINUTES`, 30 min, côté Dashboard), 403 `PAYMENT_BLOCKED` sans appeler la Saga.
  Seul un 200 avec `blocked: true` refuse ; une réponse 4xx laisse passer, mais un Dashboard injoignable ou en 5xx
  fait échouer la commande en 503 `DEPENDENCY_UNAVAILABLE` (exception levée par `ResilientClient`).
- **Idempotence** : `POST /v1/orders` avec `Idempotency-Key: web-<checkout_id>` et `idempotent=True` (le retry ne
  débite jamais deux fois : Orders renvoie la réponse enregistrée pour la même clé).
- **Traduction des erreurs de la Saga** : 402 → `PAYMENT_REFUSED` ; 409 → `INSUFFICIENT_STOCK`, `PRODUCT_UNAVAILABLE`,
  `IDEMPOTENCY_IN_PROGRESS` (message français) ; autre 4xx → 502 `ORDER_ERROR`. Un 5xx d'Orders (par exemple Payments
  indisponible) ou une panne réseau, après le retry, devient 503 `DEPENDENCY_UNAVAILABLE` : le navigateur garde alors
  la même clé et peut réessayer sans risque de double débit.
- **Limite de débit** (`limit`) : fenêtre glissante de 10 min en mémoire, par action (`checkout`, `register`, `login`,
  `lookup`), par IP (`X-Real-IP`) : 20, et par e-mail : 8 ; au-delà 429 `TOO_MANY_ATTEMPTS` + `Retry-After: 120`.
  `_purge` supprime au plus une fois par minute les clés sans tentative depuis 10 min : la mémoire suit le trafic récent.
- **Suivi et historique** (`customer_orders`) : `GET /v1/orders?customer_id=&limit=100`, puis `cursor=next_cursor`
  tant qu'Orders en renvoie un (50 pages, soit 5 000 commandes, au plus) ; le suivi s'arrête dès que la référence est
  trouvée. Une réponse non 200 d'Orders donne 502 `ORDER_ERROR`.
- **Jeton de service indisponible** : Auth arrêté ou en erreur > 503 `DEPENDENCY_UNAVAILABLE` (`ServiceTokenProvider`).
- **Mots de passe** : scrypt (`n=2**14, r=8, p=1`, sel de 16 octets), format `scrypt$<sel>$<empreinte>`, comparaison
  à temps constant. **Session** : jeton `token_urlsafe(32)`, seule son empreinte SHA-256 est stockée ; cookie
  `ws_session` HttpOnly, `SameSite=Lax`, 30 jours, `Secure` seulement si `COOKIE_SECURE=true`.
- **Données de carte** : shop ne reçoit jamais le numéro ; seulement `card_last4` + `card_fingerprint` (simulation) ou
  `stripe_payment_method` (`pm_...`), transmis tels quels à Orders puis à Payments.

### Adresse, carte et livraison

- **Adresse de livraison** obligatoire au paiement (`shipping`: adresse, code postal, ville), transmise à Orders.
- **Anti-fraude par carte** (`services/card_guard.py`, table `shop.card_failures`) : une carte refusée 3 fois en
  30 minutes est bloquée 30 minutes (403 `CARD_BLOCKED`), même si l'e-mail change. La carte est reconnue par son
  empreinte SHA-256 calculée dans le navigateur ; le numéro n'arrive jamais ici. Complète le blocage par client (Spark).
- **Suivi** (`GET /api/orders/lookup`) : adresse et livraison (livreur, statut) et, tant qu'elle est en cours, le
  **code à 4 chiffres à donner au livreur** (seule preuve de remise acceptée par Orders).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  autonumber
  participant B as Navigateur (Checkout.tsx)
  participant N as Nginx storefront
  participant S as shop
  participant O as orders
  participant D as dashboard
  participant P as payments
  B->>N: POST /api/checkout (checkout_id, e-mail, lignes, carte)
  N->>S: proxy /api/checkout (X-Real-IP)
  S->>S: limite de débit IP / e-mail
  S->>O: GET /v1/customers?email= (404 -> POST /v1/customers)
  S->>D: GET /v1/fraud/customers/{cid}
  alt client bloqué
    S-->>B: 403 PAYMENT_BLOCKED
  else autorisé
    S->>O: POST /v1/orders (Idempotency-Key web-checkout_id)
    O->>P: Saga : prix, réservation, POST /v1/payments (customer_id, empreinte)
    O-->>S: 201 paid / 402 / 409
    S-->>B: 201 {order_ref...} ou erreur traduite
  end
  P-->>D: (asynchrone) payments.v1 -> FraudDetectionJob -> analytics.alerts
```

Le bloc final montre la boucle de fraude : trois refus, trois cartes différentes ou six tentatives en 10 minutes pour
un même client produisent une alerte critique (`data/spark-streaming/alert_rules.yaml`, section `fraud`), lue par le Dashboard au
paiement suivant. Il faut le profil `stream` pour que cette boucle fonctionne ; sans lui, aucun client n'est bloqué.

## 6. Démarrage et exécution

Démarré avec le socle (`make up`), avec `storefront`. Prérequis : le rôle `svc_shop` et le schéma `shop` dans
PostgreSQL (`shop` dans `PG_SERVICE_SCHEMAS`, `SHOP_DB_PWD` dans `.env`). Sur une base déjà initialisée :
`make db-add-schema NAME=shop` puis la migration `data/databases/postgres/migrations/2026-11-03_shop_fraude.sql`.

```bash
docker compose up -d --build shop storefront     # ou make restart s=shop
make logs s=shop
```

| Variable | Rôle | Défaut |
|---|---|---|
| `DATABASE_URL` | `postgresql://svc_shop:${SHOP_DB_PWD}@postgres:5432/${POSTGRES_DB}` | (compose) |
| `SHOP_DB_PWD` | Mot de passe du rôle `svc_shop` | `CHANGE_ME` (`.env.example`, remplacé par `make init`) |
| `SVC_API_KEY` | Clé du compte technique `svc-web` (compose : `${SVC_WEB_API_KEY}`) | généré par `make init` |
| `STRIPE_PUBLISHABLE_KEY` | Clé publique Stripe de **test** (`pk_test_...`) renvoyée par `/api/config` ; vide = simulation | vide |
| `AUTH_URL` | Adresse d'Auth pour le jeton de service | `http://auth:8000` |
| `ORDERS_URL`, `CATALOG_URL`, `INVENTORY_URL`, `DASHBOARD_URL` | Adresses internes (valeurs par défaut du code, non passées par le compose) | `http://<service>:8000` |
| `SVC_CLIENT_ID` | Identifiant du compte technique (code) | `svc-web` |
| `SESSION_DAYS`, `COOKIE_SECURE` | Durée de session, cookie `Secure` derrière HTTPS (code) | `30`, `false` |
| `CHECKOUT_PER_IP_PER_10MIN`, `CHECKOUT_PER_EMAIL_PER_10MIN` | Plafonds de la limite de débit (code) | `20`, `8` |
| `JWT_PUBLIC_KEY_PATH`, `OTLP_ENDPOINT`, `LOG_LEVEL`, `TZ` | Communs | `/run/secrets/jwt_public.pem`, `otel-collector:4317`, `INFO`, `Europe/Paris` |

Le paiement Stripe réel (mode test) exige **aussi** `STRIPE_SECRET_KEY` dans le service payments (voir
[payments](../payment-service/README.md)).

## 7. Exemples pratiques

```bash
curl -s localhost:8090/api/config
# {"stripe_publishable_key":null,"payment_provider":"simulation"}

curl -s "localhost:8090/api/products?category=automatique&sort=prix-croissant" | head -c 300
# {"items":[{"productId":"WS-0000..","name":"...","currentPrice":{"cents":...},...}],"total":...}

curl -s localhost:8090/api/products/WS-000001 | python3 -m json.tool | grep available

# Commande en invité, paiement simulé (4242 accepté ; une carte finissant par 0000 est refusée)
FP=$(printf 'watchstore:4242424242424242' | sha256sum | cut -d' ' -f1)
curl -s -X POST localhost:8090/api/checkout -H 'Content-Type: application/json' -d '{
  "checkout_id":"'$(cat /proc/sys/kernel/random/uuid)'","email":"alice@example.com","first_name":"Alice","last_name":"Martin",
  "lines":[{"product_id":"WS-000001","quantity":1}],
  "payment":{"method":"card","card_last4":"4242","card_fingerprint":"'$FP'"}}'
# 201 {"order_id":"...","order_ref":"WS-2026-000123","status":"paid","total_cents":...}

curl -s "localhost:8090/api/orders/lookup?email=alice@example.com&ref=WS-2026-000123"
```

```sql
-- Comptes et sessions actives (pgAdmin, base watchstore)
SELECT a.email, count(s.*) AS sessions FROM shop.accounts a
LEFT JOIN shop.sessions s ON s.account_id = a.account_id AND s.expires_at > now() GROUP BY a.email;
```

| Pour… | Ouvrir |
|---|---|
| Ajouter un champ produit à la boutique | `app/clients/catalog_client.py` (`PRODUCT_FIELDS`), puis `ui/storefront/src/api.ts` et `format.ts` |
| Changer un message d'erreur de paiement | `app/services/checkout_service.py` (`checkout`) |
| Changer les plafonds anti-rafale | `app/core/config.py` (`Settings`) ou variables d'environnement dans `compose.yaml` |
| Changer la règle de blocage | `data/spark-streaming/alert_rules.yaml`, `data/spark-streaming/jobs/fraud_detection.py` et `data/dashboard-api/app/main.py` (`fraud_status`) |
| Changer le relais `/api` | `ui/storefront/default.conf.template` |

## 8. Guide de navigation et de maintenance

- **Logs** : `make logs s=shop` ; Loki `{service="shop"}`. Événements utiles : `rate_limited`, `checkout_blocked_fraud`,
  `catalog_error`, `account_created`.
- **Route Traefik** : le modèle `make new-service` prévoyait une route publique `/v1/shop` via la gateway ; le
  `compose.yaml` actuel n'a **aucun** label Traefik : l'API n'est joignable que par le Nginx du storefront.
- **Contrat et tests** : toute route ajoutée ou modifiée se décrit d'abord dans `contracts/openapi/shop.v1.yaml`
  (Swagger l'affiche seul et dans « Toutes les API », serveur `8090/api` redéclaré par chemin), puis `make gen` et un
  test dans `tests/`. Droits du compte `svc-web` (`orders:create`, `fraud:read`) : `docs/security/rbac_matrix.md`.
- **Erreurs fréquentes** :
  - 502 `CATALOG_ERROR` : réponse 4xx du Catalog ou erreurs GraphQL (voir `catalog_error` dans les logs).
  - 503 `DEPENDENCY_UNAVAILABLE` : service interne injoignable ou en 5xx après le retry, ou disjoncteur ouvert (15 s).
  - 401 au démarrage des appels : `SVC_WEB_API_KEY` différente de celle semée par `seed-auth`.
  - Erreur PostgreSQL « role svc_shop does not exist » / mot de passe : schéma non créé (voir section 6).
  - « Mot de passe SHOP_DB_PWD absent du .env » à l'initialisation de PostgreSQL : `.env` créé avant l'arrivée de la
    boutique ; `make init` ajoute la clé manquante (et signale `shop` à ajouter à `PG_SERVICE_SCHEMAS`).
- **Pièges** : la limite de débit est en mémoire (perdue au redémarrage, propre à chaque réplica) ;
  `STRIPE_PUBLISHABLE_KEY` sans `STRIPE_SECRET_KEY` côté payments fait passer le paiement en simulation (aucun débit
  Stripe). Le suivi et l'historique dépendent de la pagination par curseur d'Orders (`next_cursor`) : avec une
  version d'Orders qui renverrait toujours `next_cursor: null`, seules les 100 dernières commandes seraient vues.

---
Liens : [README parent (services)](../README.md) · [app/](app/README.md) · [tests/](tests/README.md) · [ui/storefront/](../../ui/storefront/README.md)
