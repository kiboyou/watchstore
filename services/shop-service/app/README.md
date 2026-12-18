# services/shop-service/app : code de la boutique

## 1. Présentation et rôle

Paquet Python `app`, chargé par uvicorn (`app.main:app`, port 8000) dans l'image construite par `../Dockerfile`.
Il sert l'API publique du navigateur sous `/api` : catalogue, comptes clients facultatifs, commande et paiement, suivi.
Le code suit le découpage imposé par le cours : un dossier par responsabilité, comme les couches d'un projet Spring Boot.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  NG["Nginx storefront<br/>location /api/"] -->|"HTTP"| R["routers/<br/>catalog, account, checkout"]
  MAIN["main.py<br/>create_app, lifespan"] --> R
  R --> SEC["security/<br/>rate_limit, passwords"]
  R --> S["services/<br/>catalog, account, checkout"]
  S --> C["clients/<br/>catalog, inventory, orders, dashboard"]
  C -->|"HTTP + jeton svc-web"| INT["Catalog, Inventory,<br/>Orders, Dashboard"]
  S --> REPO["repositories/<br/>account_repository.py"] -->|"SQL"| PG[("PostgreSQL shop")]
  MAIN --> CORE["core/config.py"]
```

## 3. Structure détaillée

```
app/
├── __init__.py
├── main.py                     point d'entrée : application, lifespan, inclusion des routers
├── routers/
│   ├── catalog.py              GET /api/config, /api/products, /api/products/{product_id}
│   ├── account.py              /api/account/register, login, logout, me, orders
│   └── checkout.py             POST /api/checkout, GET /api/orders/lookup
├── schemas/
│   ├── account.py              Register, Login
│   ├── checkout.py             Line, Card, Checkout
│   └── contract_models.py      GÉNÉRÉ depuis contracts/openapi/shop.v1.yaml (non importé)
├── services/
│   ├── catalog_service.py      configuration du paiement, liste et fiche des produits ACTIVE
│   ├── account_service.py      sessions (cookie ws_session), inscription, connexion, historique
│   └── checkout_service.py     client Orders, contrôle de fraude, commande, suivi
├── clients/
│   ├── catalog_client.py       requêtes GraphQL (PRODUCT_FIELDS), gql()
│   ├── inventory_client.py     available()
│   ├── orders_client.py        clients, commandes, pagination next_cursor
│   └── dashboard_client.py     is_blocked() (état de fraude)
├── repositories/
│   └── account_repository.py   SQL de shop.accounts et shop.sessions
├── security/
│   ├── passwords.py            scrypt, token_hash (SHA-256 du jeton de session)
│   └── rate_limit.py           limit(), _purge(), _hits (anti-rafale en mémoire)
└── core/
    └── config.py               Settings et instance settings
```

| Dossier | Équivalent Spring Boot | Rôle |
|---|---|---|
| `main.py` | classe `@SpringBootApplication` | `create_app`, lifespan (pool asyncpg 1 à 5, `ServiceTokenProvider` et quatre `ResilientClient` : timeouts 0,5 s / 8 s, 1 retry, disjoncteur 5 échecs / 15 s, 40 appels simultanés), `include_router`. |
| `routers/` | `controller` | Routes `/api/...` : limite de débit puis appel d'un service. Aucune règle métier. |
| `schemas/` | `dto` | Modèles Pydantic des corps de requête (422 si invalide) et `contract_models.py` généré. |
| `services/` | `service` | Produits `ACTIVE` seulement, tri par défaut `NEWEST`, sessions, 403 `PAYMENT_BLOCKED` sans appel à la Saga, traduction des codes d'Orders (402, 409, 502), suivi par e-mail + référence. |
| `clients/` | `client` (`RestTemplate`, `WebClient`) | Appels HTTP aux services internes par `ResilientClient` ; `gql()` lève 502 `CATALOG_ERROR`, `customer_orders()` 502 `ORDER_ERROR`. |
| `repositories/` | `repository` | Seul SQL du service (schéma `shop`, rôle `svc_shop`). |
| `security/` | configuration Spring Security | Mots de passe scrypt, empreinte des jetons de session, limite par IP (`X-Real-IP`) et par e-mail sur 10 min (429 + `Retry-After`). |
| `core/` | `application.yml` + `@Configuration` | `Settings` : URL des services, compte `svc-web`, `stripe_publishable_key`, durée de session, `cookie_secure`, plafonds anti-rafale. |

Dossiers non créés : `models/` (lignes asyncpg manipulées telles quelles, tables décrites en SQL dans
`data/databases/postgres/sql/11_shop.sql`), `exceptions/` (format commun `ApiError` de `watchstore_common.errors`).

## 4. Fonctionnement technique et fonctionnel

- Les objets du lifespan sont dans `app.state` (`pool`, `orders`, `catalog`, `inventory`, `dashboard`) ; les routers
  passent `request.app.state` aux services, qui passent le bon client aux modules de `clients/`.
- `rate_limit.limit()` : fenêtre glissante `WINDOW_S` (10 min) par action, IP et e-mail ; les clés inactives sont purgées
  au plus une fois par minute (`PURGE_EVERY_S`). L'état est propre à chaque réplica.
- `orders_client.customer_orders()` : générateur asynchrone qui suit `next_cursor` (pages de 100, `MAX_ORDER_PAGES` = 50).
- `checkout_service.customer_for()` : client Orders par e-mail, création si absent (409 concurrent > relecture).
- Règles métier : un client bloqué par la fraude reçoit 403 sans appel à la Saga ; le même `checkout_id` renvoie
  toujours la même commande (`Idempotency-Key: web-<checkout_id>`) ; un compte n'est jamais nécessaire pour commander ;
  les tables `shop` ne contiennent ni numéro de carte ni mot de passe en clair.

## 5. Flux de données et interactions

1. Nginx relaie `/api/...` ; FastAPI valide le corps avec `schemas/` (422 si invalide).
2. Les routes catalogue lisent Catalog (GraphQL) et Inventory ; les routes compte lisent ou écrivent `shop.*`.
3. `POST /api/checkout` : `rate_limit.limit` > `checkout_service.customer_for` (Orders) > `dashboard_client.is_blocked` >
   `orders_client.create_order` (la Saga appelle Catalog, Inventory, Payments) > `{order_id, order_ref, status, total_cents}`.
4. Les erreurs passent par `ApiError` (format commun `{code, message, trace_id}`) et sont affichées telles quelles par
   le front (`ui/storefront/src/api.ts`).

## 6. Démarrage et exécution

```bash
docker compose up -d --build shop         # code copié dans l'image : reconstruire après modification
ruff check services/shop-service          # lint (règles du ruff.toml racine)
```

Variables : voir [../README.md](../README.md), section 6 ; valeurs par défaut dans `core/config.py`.

## 7. Exemples pratiques

```bash
curl -s -c /tmp/ws.txt -X POST localhost:8090/api/account/register -H 'Content-Type: application/json' \
  -d '{"email":"bob@example.com","password":"motdepasse-long","first_name":"Bob","last_name":"Durand"}'
# 201 {"email":"bob@example.com","first_name":"Bob","last_name":"Durand","created_at":"..."}  + cookie ws_session
curl -s -b /tmp/ws.txt localhost:8090/api/account/orders      # {"items":[...]}
```

| Pour… | Ouvrir |
|---|---|
| Ajouter une route | `routers/` (respecter le préfixe `/api`, relayé par Nginx), règle dans `services/` |
| Changer les messages d'erreur de paiement | `services/checkout_service.py` (`checkout`) |
| Ajouter un champ produit | `clients/catalog_client.py` (`PRODUCT_FIELDS`) |
| Changer le hachage des mots de passe | `security/passwords.py` (garder la lecture de l'ancien format) |

## 8. Guide de navigation et de maintenance

- Un nouveau service appelé = un module dans `clients/`, un `ResilientClient` de plus dans le lifespan de `main.py`
  et, si besoin, un scope de plus pour `svc-web` (`services/auth-service/app/seed.py`).
- Logs : `make logs s=shop` ; tous les modules écrivent par `log(logger, ...)` avec le logger `shop`.
- Les tests remplacent `app.state.<service>` par des doubles et vident `security.rate_limit._hits` entre deux tests.

---
Liens : [README parent (services/shop-service)](../README.md)
