# contracts/openapi/ : contrats REST (OpenAPI 3.1)

## 1. Présentation et rôle

Un fichier OpenAPI 3.1 par service REST, écrit **avant le code** (contract-first). Chaque fichier décrit les routes
publiques du service (sous `/v1`, derrière Traefik ; `shop.v1.yaml` : sous `/api`, derrière le Nginx du storefront), les corps de requête et de réponse, les codes d'erreur et les
rôles attendus (dans `description`). Il sert à la fois de documentation (Swagger UI), de source de génération (modèles
Pydantic des services Python, types TypeScript du front) et de référence pour les tests.

Le catalogue n'a pas de fichier ici : son API est en GraphQL (`contracts/graphql/`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  O["contracts/openapi/<br/>*.v1.yaml"]
  O -->|"datamodel-codegen (CI diff -q)"| CM["services/svc/app/<br/>contract_models.py"]
  O -->|"openapi-typescript<br/>scripts/gen-api.mjs"| TS["ui/console/src/api/<br/>generated/svc.ts"]
  O -->|"monté en lecture seule<br/>/usr/share/nginx/html/contracts"| SW["Swagger UI :8083"]
  O -->|"merge_contracts.py<br/>(build de l'image)"| ALL["« Toutes les API »<br/>watchstore.v1.json"]
  ALL --> SW
  CI["validate_contracts.py<br/>(CI + pre-commit)"] -.-> O
```

- **Entrant** : services Python (modèles générés), front (types générés), Swagger UI, CI et pre-commit.
- **Sortant** : aucun.
- **Protocole décrit** : HTTP REST JSON, authentification `bearerAuth` (JWT), serveur `http://localhost:8080/v1` ;
  exception `shop.v1.yaml` : serveur `http://localhost:8090/api` (redéclaré sur chaque chemin pour la vue fusionnée),
  sans JWT, session client en cookie `ws_session` (`sessionCookie`).

## 3. Structure détaillée

```
contracts/openapi/
├── README.md
├── auth.v1.yaml
├── dashboard.v1.yaml
├── inventory.v1.yaml
├── logs.v1.yaml
├── orders.v1.yaml
├── payments.v1.yaml
└── shop.v1.yaml
```

Chaque fichier commence par un bloc de commentaires `#` (rôle, routes, consommateurs). Aucun n'est généré.

| Fichier | Service (code) | Routes | Composants notables |
|---|---|---|---|
| `auth.v1.yaml` | `services/auth-service` | `POST /auth/login`, `/auth/token`, `/auth/refresh` ; `GET /auth/verify` (ForwardAuth), `/auth/me` ; `/admin/users` (GET, POST), `/admin/users/{user_id}` (PATCH, DELETE), `/admin/users/{user_id}/password`, `/admin/roles` (GET, POST), `/admin/clients`, `/admin/denials` | `Role`, `TokenPair`… ; routes de connexion publiques (`security: []`) |
| `dashboard.v1.yaml` | `data/dashboard-api` | `GET /dashboard/summary`, `/dashboard/orders-hourly`, `/dashboard/alerts`, `/dashboard/alerts/stream` (SSE), `/logistics/warehouses/fill-rate`, `/platform/pipeline`, `/platform/health`, `/fraud/customers/{customer_id}` (interne, scope `fraud:read`) | lecture seule ; schémas en ligne (donc pas de `contract_models.py`) |
| `inventory.v1.yaml` | `services/stock-service` | `GET /warehouses` ; `GET`/`PUT /inventory/{product_id}` ; `GET /inventory/low-stock` ; `POST /reservations`, `/reservations/{reservation_id}/release`, `/reservations/{reservation_id}/confirm` | `ProductId` (`^WS-[0-9]{6}$`), `Warehouse`, `StockLevel`, `Reservation` |
| `logs.v1.yaml` | `services/logs-service` | `GET /logs/search`, `/logs/trace/{trace_id}`, `/logs/stats`, `/logs/services`, `/audit`, `/audit/verify` | `Level`, `LogLine`, `AuditEvent` |
| `orders.v1.yaml` | `services/orders-service` | `GET`/`POST /orders` ; `GET /orders/{order_id}` ; `PATCH /orders/{order_id}/status` ; `GET /order-lines/exists` ; `POST /customers` | `CreateOrderRequest`, `StatusChangeRequest`, `Order`, `OrderStatus`, `Error`, en-tête `IdempotentReplayed` |
| `payments.v1.yaml` | `services/payment-service` | `GET`/`POST /payments` ; `GET /payments/{payment_id}` | `Payment`, `Error` |
| `shop.v1.yaml` | `services/shop-service` | `GET /config`, `/products`, `/products/{product_id}` ; `POST /account/register`, `/account/login`, `/account/logout` ; `GET /account/me`, `/account/orders` ; `POST /checkout` ; `GET /orders/lookup` | `CheckoutRequest`, `CheckoutResult`, `Product`, `Profile`, `OrderTracking`, `Error` ; sécurité `sessionCookie` |

## 4. Fonctionnement technique et fonctionnel

- **Génération Python** : `make gen` régénère, pour chaque service qui a un contrat et un `app/contract_models.py`,
  ce fichier avec `datamodel-codegen` (`pydantic_v2.BaseModel`, Python 3.12, `--use-annotated`) ; le job CI `python`
  lance la même commande et la compare au fichier versionné (`diff -q`). Les services importent ces modèles (ex. `CreateOrderRequest`, `StatusChangeRequest` dans
  `services/orders-service/app/main.py`). Les fichiers `contract_models.py` sont générés : ne pas les modifier à la main.
- **Génération TypeScript** : `ui/console/scripts/gen-api.mjs` lance `openapi-typescript` pour orders, inventory,
  payments, auth, dashboard et logs (`npm run gen:api`, inclus dans `npm run build`). La console n'appelle pas shop :
  les types de la boutique sont écrits à la main (`ui/storefront/src/api.ts`).
- **Swagger UI** : `gateway/swagger/contracts-entrypoint.sh` liste au démarrage les `*.yaml` présents (aucune
  configuration à ajouter) ; `gateway/swagger/merge_contracts.py` fusionne tous les contrats (et le GraphQL) en
  « Toutes les API » à la construction de l'image (`gateway/swagger`).
- **Validation** : `ci/validate_contracts.py` (`openapi_spec_validator.validate`) en CI, dans `make test` et en
  pre-commit.
- **Règles communes** : erreurs au format `{code, message, trace_id}` (`libs/python/.../errors.py`), en-tête
  `Idempotency-Key` sur les écritures de la Saga, rôles listés dans `description` de chaque route
  (appliqués par `require_role` dans le code, voir `docs/security/rbac_matrix.md`).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant Dev as Développeur
  participant Y as orders.v1.yaml
  participant CI as CI
  participant S as services/orders-service
  participant F as frontend
  Dev->>Y: ajoute un champ à CreateOrderRequest
  Dev->>S: régénère contract_models.py et adapte le code
  Dev->>F: npm run gen:api, adapte l'écran
  CI->>Y: validate_contracts.py
  CI->>S: datamodel-codegen puis diff -q
  CI->>F: npm ci && npm run build (tsc)
```

## 6. Démarrage et exécution

Rien à lancer pour les contrats. Pour les consulter : `make up` puis http://localhost:8083.

| Variable | Rôle | Défaut |
|---|---|---|
| `SWAGGER_PORT` | Port de Swagger UI | `8083` |
| `GATEWAY_PORT` | Port de la gateway, serveur des contrats (`http://localhost:8080/v1`) | `8080` |
| `PAYMENT_LIMIT_CENTS` | Seuil de refus décrit dans `payments.v1.yaml` | `500000` |

## 7. Exemples pratiques

```bash
# Valider tous les contrats
pip install openapi-spec-validator graphql-core pyyaml jsonschema && python ci/validate_contracts.py
# OK  contracts/openapi/auth.v1.yaml
# ...

# Régénérer tous les modèles Python (mêmes options que la CI)
make gen

# Équivalent pour un seul service (Paiement)
datamodel-codegen --input contracts/openapi/payments.v1.yaml --input-file-type openapi \
  --output services/payment-service/app/schemas/contract_models.py --output-model-type pydantic_v2.BaseModel \
  --target-python-version 3.12 --use-annotated \
  --custom-file-header "# Généré depuis contracts/openapi/payments.v1.yaml par 'make gen'. Ne pas modifier à la main."

# Lister les routes d'un contrat
grep -nE '^  /' contracts/openapi/orders.v1.yaml
```

| Je cherche… | Fichier |
|---|---|
| Le corps de `POST /v1/orders` | `orders.v1.yaml`, `CreateOrderRequest` |
| Les règles de refus de paiement | `payments.v1.yaml`, `info.description` |
| Le format d'une alerte du Dashboard | `dashboard.v1.yaml`, `/dashboard/alerts` |
| Les filtres de recherche de logs | `logs.v1.yaml`, `/logs/search` |

## 8. Guide de navigation et de maintenance

- **Nouvelle route** : la décrire ici, valider, `make gen` (si le service a un `contract_models.py`), coder, puis
  `npm run gen:api` si le front l'utilise.
- **Nouveau service** : déposer `<nom>.v1.yaml` (même structure : `openapi: 3.1.0`, `servers`, `bearerAuth`). Swagger UI
  l'affiche seul ; l'ajouter à la liste de `ui/console/scripts/gen-api.mjs` si le front l'appelle, et à la matrice du job
  CI `python` pour la comparaison des modèles.
- **Changement incompatible** : créer `<nom>.v2.yaml` au lieu de modifier le `v1`.
- **Erreurs fréquentes** : `diff -q` en échec dans la CI (modèles non régénérés) ; `ERR` de `validate_contracts.py`
  (YAML invalide, `$ref` cassée) ; `tsc` en échec dans le job `front`.
- **Pièges** : `data/dashboard-api` n'a pas de `contract_models.py` (schémas en ligne seulement : y ajouter un schéma
  nommé impose `make gen` et un fichier versionné) ; la description de `orders.v1.yaml` cite schemathesis, absent de
  la CI ; dans un mapping en ligne `{ ... }`, une description contenant une virgule doit être entre guillemets (sinon
  la virgule crée une clé parasite que `validate_contracts.py` refuse parfois, ou pas : vérifier le YAML chargé).

---
Liens : [README parent](../README.md)
