# Service catalog (PHP / Symfony)

CRUD GraphQL des montres sur MongoDB. Le serveur est **construit depuis le contrat** :
`contracts/graphql/catalog.v1.graphql` est copié dans l'image et chargé par `BuildSchema` (ADR-016).
La directive `@auth` du contrat est appliquée à chaque champ.

| | |
|---|---|
| Point d'entrée | `POST /v1/catalog/graphql` |
| Données | MongoDB `catalog.products` (replica set), images dans MinIO `watchstore-media` |
| Événements | aucun code Kafka : Debezium lit le change stream (ADR-018) |
| Appels sortants | Stock (création du stock, lecture), Commandes (produit déjà commandé ?) avec circuit breaker Ganesha sur Redis |
| Gabarits d'attributs | `contracts/catalog/attribute_templates.json` (lu dans l'image sous /contracts) |

## 1. Présentation et rôle

Le service **catalog** est le référentiel produit de WatchStore : il stocke les fiches des montres
(marque, catégorie, prix en centimes, attributs propres à chaque catégorie, images, promotion) et les
expose en **GraphQL** au front SolidJS (onglet « Catalogue ») et au service **Orders**, qui y lit le prix
courant pendant la Saga (`productsByIds`).

Fonctionnalités :

- lecture : `product`, `products` (filtres, tri, pagination par curseur), `productsByIds`, `brands` ;
- écriture : `createProduct` (avec validation des attributs et création du stock initial dans Inventory),
  `updateProduct` (verrou optimiste sur `version`), `archiveProduct`, `restoreProduct`,
  `deleteProduct` (refusé si le produit a déjà été commandé), `launchBlackFriday` (promotion groupée) ;
- champs calculés : `currentPrice` (promotion appliquée pendant sa période), `stock` et `totalAvailable`
  (lus dans Inventory, un appel par produit partagé par les deux champs), `images[].url` (URL MinIO
  présignée de l'image d'origine, argument `width` ignoré) ;
- contrôle d'accès champ par champ selon la directive `@auth` du contrat ;
- conventions communes : `/healthz`, `/metrics`, logs JSON au format commun, traces OpenTelemetry.

C'est le seul service PHP du projet ; il s'appuie sur la bibliothèque `libs/php/watchstore-common`
(JWT, logs JSON, client HTTP résilient).

Requêtes et mutations hors CRUD :

- `brands` : marques distinctes des produits actifs, triées (admin, catalog_manager, analyst, logistics).
- `launchBlackFriday(input: { percent, startsAt, endsAt, category?, productIds?, launchedBefore?, code? })` :
  pose la même `promotion` sur tous les produits **actifs** sélectionnés (critères cumulés, au moins un),
  incrémente `version` et met à jour `updated_at` ; renvoie `affectedCount`. Le prix catalogue ne change pas :
  `currentPrice` applique la remise entre `startsAt` et `endsAt` (admin, catalog_manager).

```graphql
mutation { launchBlackFriday(input: { percent: 30, category: AUTOMATIQUE,
  startsAt: "2026-11-27T00:00:00+01:00", endsAt: "2026-11-30T23:59:59+01:00" }) { affectedCount } }
```

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  FRONT["Front SolidJS<br/>onglet Catalogue"] -->|"HTTP POST /v1/catalog/graphql"| TRAEFIK["Traefik :8080<br/>api-chain : débit + ForwardAuth"]
  TRAEFIK -->|"ForwardAuth GET /v1/auth/verify"| AUTH["auth :8000"]
  TRAEFIK -->|"HTTP :8000"| CAT["catalog<br/>FrankenPHP + Symfony"]
  ORDERS["orders (Saga)"] -->|"GraphQL productsByIds<br/>jeton svc-orders, direct :8000"| CAT
  CAT -->|"POST /v1/auth/token<br/>jeton svc-catalog"| AUTH
  CAT -->|"PUT / GET /v1/inventory/{id}<br/>ResilientClient"| INV["inventory :8000"]
  CAT -->|"GET /v1/order-lines/exists<br/>ResilientClient"| ORDERS
  CAT -->|"MongoDB driver"| MONGO[("MongoDB rs0<br/>catalog.products, catalog.counters")]
  CAT -->|"cache jeton, disjoncteur,<br/>métriques"| REDIS[("Redis")]
  CAT -.->|"URL présignées (pas d'appel)"| MINIO[("MinIO<br/>watchstore-media")]
  MONGO -->|"change stream<br/>Debezium"| KAFKA[["Kafka<br/>watchstore.catalog.v1"]]
  KAFKA --> LAKE["Lake raw (PySpark)"]
  CAT -->|"stdout JSON, pilote fluentd"| FB["Fluent Bit → Loki"]
  PROM["Prometheus"] -->|"GET /metrics"| CAT
  CAT -->|"OTLP/HTTP :4318"| OTEL["otel-collector → Jaeger"]
```

| Sens | Avec qui | Protocole | Détail |
|---|---|---|---|
| Entrant | Front (via Traefik) | HTTP + GraphQL | `POST /v1/catalog/graphql`, jeton utilisateur |
| Entrant | Orders | HTTP + GraphQL direct (`CATALOG_URL=http://catalog:8000`) | `productsByIds` pendant la Saga (`services/orders-service/app/saga.py`) |
| Entrant | Prometheus | HTTP | `GET /metrics` toutes les 2 s (label `prometheus.scrape=true`) |
| Sortant | Auth | HTTP REST | `POST /v1/auth/token` (compte technique `svc-catalog`) |
| Sortant | Inventory | HTTP REST | `PUT /v1/inventory/{id}` (stock initial), `GET /v1/inventory/{id}` (stock affiché) |
| Sortant | Orders | HTTP REST | `GET /v1/order-lines/exists?product_id=` avant suppression |
| Sortant | MongoDB | protocole MongoDB | base `catalog`, collections `products` et `counters`, utilisateur `svc_catalog` |
| Sortant | Redis | protocole Redis | jeton de service, état du disjoncteur Ganesha, métriques promphp |
| Indirect | Kafka | change stream Debezium | `watchstore.catalog.v1` (connecteur `watchstore-mongo-catalog`, profil `stream`) |
| Sortant | Fluent Bit, otel-collector | logs stdout, OTLP/HTTP | voir section 4 |

## 3. Structure détaillée

```
services/catalog-service/
├── README.md                 ce fichier
├── compose.yaml              service Docker « catalog » (inclus par le compose.yaml racine)
├── composer.json             dépendances PHP, autoload PSR-4, scripts test et stan
├── config/                   configuration Symfony
│   ├── bundles.php
│   ├── routes.yaml
│   ├── services.yaml
│   └── packages/
│       ├── framework.yaml
│       └── monolog.yaml
├── public/
│   └── index.php             point d'entrée HTTP (FrankenPHP)
├── src/
│   ├── Kernel.php
│   ├── Catalog/              métier : résolveurs, accès MongoDB, gabarits, URL d'images
│   ├── Controller/           routes HTTP : GraphQL, /healthz, /metrics
│   ├── EventListener/        écouteurs du noyau : traces, métriques, refus d'accès
│   ├── GraphQL/              construction du schéma depuis le contrat, erreurs client
│   └── Infra/                jeton de service, traces OTLP, métriques Prometheus
└── tests/
    └── Unit/                 tests PHPUnit (gabarits, pagination, document Mongo, JWT, jeton de service, télémétrie)
```

Non versionnés : `vendor/` (créé par `composer install`), `var/` (cache Symfony, créé dans l'image).

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : build depuis `services/catalog-service/Dockerfile` (`SERVICE_DIR=services/catalog-service`), variables d'environnement, clé publique JWT montée, labels Traefik (`PathPrefix(/v1/catalog)`, `api-chain@file`) et Prometheus. Dépend de `fluent-bit`, `mongo` (healthy), `redis` (healthy). |
| `composer.json` | **Configuration** : PHP ≥ 8.3, Symfony 7, `webonyx/graphql-php`, `mongodb/mongodb`, `aws/aws-sdk-php`, `promphp/prometheus_client_php`, OpenTelemetry, `watchstore/common` (dépôt `path` vers `../../libs/php/watchstore-common`, réécrit en `/libs/php` dans l'image). Scripts `test` et `stan`. `.env` désactivé (`disable_dotenv`). |
| `config/` | Bundles, routes par attributs, conteneur de services : voir [config/README.md](config/README.md). |
| `public/index.php` | **Point d'entrée** HTTP servi par FrankenPHP : [public/README.md](public/README.md). |
| `src/` | Code de l'application (`App\`) : [src/README.md](src/README.md). |
| `tests/Unit/` | Tests unitaires : [tests/Unit/README.md](tests/Unit/README.md). |

Fichiers lus à l'exécution mais situés hors du dossier (copiés sous `/contracts` dans l'image) :
`contracts/graphql/catalog.v1.graphql` (schéma) et `contracts/catalog/attribute_templates.json` (gabarits).

## 4. Fonctionnement technique et fonctionnel

**Schéma construit depuis le contrat (ADR-016).** `App\GraphQL\SchemaFactory` lit le SDL avec
`BuildSchema::build()` à chaque requête ; aucun type GraphQL n'est écrit en PHP. Les résolveurs viennent
de `App\Catalog\Resolvers::map()`. L'union `ProductAttributes` est résolue par la catégorie
(`automatique` → `AutomaticAttributes`, `quartz` → `QuartzAttributes`, `connectee` → `SmartAttributes`,
`bracelet` → `StrapAttributes`) ; les champs camelCase sont lus dans les clés snake_case de MongoDB.

**Authentification et rôles.**

1. `GraphQLController` vérifie le JWT RS256 avec la clé publique (`JwtVerifier::verify`) : jeton absent,
   expiré ou invalide → HTTP 401, `extensions.code = UNAUTHENTICATED`.
2. `SchemaFactory` entoure chaque champ portant `@auth(roles: [...])` d'un contrôle `requireRole` ;
   un refus donne une erreur GraphQL `FORBIDDEN` (HTTP 200, `data` partiel). Chaque refus est journalisé
   avec `category="audit"` (`access_denied`).

| Opération | Rôles autorisés (contrat) |
|---|---|
| `product`, `products` | admin, catalog_manager, analyst, logistics, service_account |
| `productsByIds` | admin, service_account |
| `brands`, champs `stock` et `totalAvailable` | admin, catalog_manager, analyst, logistics |
| `createProduct`, `updateProduct`, `archiveProduct`, `restoreProduct`, `deleteProduct`, `launchBlackFriday` | admin, catalog_manager |

**Règles métier** (`src/Catalog/Resolvers.php`, `src/Catalog/ProductRepository.php`) :

| Règle | Mise en œuvre | Erreur |
|---|---|---|
| Identifiant `WS-000123` attribué par l'application | compteur atomique `catalog.counters` (`findOneAndUpdate` + `$inc`) | |
| Attributs conformes au gabarit de la catégorie (ADR-002) | `AttributeTemplates::validate` à la création et quand `attributes` est modifié | `VALIDATION_FAILED` |
| Deux modifications simultanées | `updateOne` filtré sur `version = expectedVersion`, puis `$inc version` | `VERSION_CONFLICT` |
| Produit introuvable | `updateProduct`, `archiveProduct`, `restoreProduct` | `NOT_FOUND` |
| Document conforme au validateur strict | `ProductDocument` : champ facultatif absent non écrit (jamais `null`), images en `{object_key, role}` minuscules | |
| Jeton de service indisponible (Auth arrêté, cache vide) | seulement pour `stock`, `totalAvailable`, `createProduct`, `deleteProduct` | `DEPENDENCY_UNAVAILABLE` |
| Suppression d'un produit déjà commandé interdite | appel `GET /v1/order-lines/exists` à Orders | `PRODUCT_HAS_ORDERS` (il faut archiver) |
| Archivage | `status = inactive`, `archived_at` posé ; restauration : `active`, `archived_at = null` | |
| Stock initial | `PUT /v1/inventory/{id}` `{reason: "initial", levels: [{warehouse_id, on_hand}]}` (idempotent) | |
| Black Friday | 1 à 90 %, `endsAt > startsAt`, au moins un critère (`category`, `productIds` non vide, `launchedBefore`), produits **actifs** seulement, un seul `updateMany` | `VALIDATION_FAILED` |
| Prix courant | `currentPrice = price_cents × (100 − percent) / 100` (division entière) entre `starts_at` et `ends_at`, sinon `price_cents` | |
| Montants | `Money {cents, currency: "EUR", formatted: "1 290,00 €"}` | |

**Pagination de `products`** (`src/Catalog/ProductQuery.php`). `first` vaut 20 par défaut, 100 au plus ;
le dépôt lit `first + 1` documents pour calculer `hasNextPage`. Filtres : `category`, `brand`, `status`
(ACTIVE par défaut dans le contrat), `minPriceCents`/`maxPriceCents`, `search` (index texte MongoDB
`txt_search`, langue française). Tris : `NEWEST` (défaut, `product_id` décroissant : les plus récents
d'abord), `RELEVANCE` (score texte décroissant si `search`, sinon comme `NEWEST`), `PRICE_ASC`,
`PRICE_DESC`, `NAME_ASC`, départagés par `product_id` croissant. Pagination keyset : le curseur
(base64 JSON `[champ, valeur, product_id]`) désigne le dernier élément lu et n'est valable que pour son
tri (sinon `VALIDATION_FAILED`). `totalCount` est le nombre total de produits filtrés (`countDocuments`,
exécuté seulement si le champ est demandé).

**Résilience** (`libs/php/watchstore-common/src/ResilientClient.php`, ADR-012) : timeout 2 s, 2 retries
(Symfony `RetryableHttpClient`), disjoncteur Ganesha en stratégie « taux » (ouvert à 50 % d'échecs sur 30 s
dès 5 appels, demi-ouvert après 15 s), état dans **Redis** car PHP ne garde rien en mémoire entre deux
requêtes. Un circuit ouvert ou une cible muette lève une exception de code 503 ; dans un résolveur,
graphql-php la renvoie comme « Internal server error ».

**Jeton de service** (`src/Infra/ServiceToken.php`) : le jeton du compte technique `svc-catalog`
(scopes `inventory:init`, `orders:exists`) est demandé à Auth et mis en cache dans Redis
(`svc-token:catalog`) jusqu'à une minute avant son expiration. Il n'est demandé que lorsqu'un résolveur
appelle Inventory ou Orders (`stock`, `totalAvailable`, `createProduct`, `deleteProduct`) ; un échec donne
l'erreur GraphQL `DEPENDENCY_UNAVAILABLE` sur ce champ, les autres champs répondent.

**Événements.** Aucun code Kafka : chaque écriture dans `catalog.products` est publiée par Debezium
(change stream, connecteur `watchstore-mongo-catalog`) dans `watchstore.catalog.v1` ; ces messages ne
suivent pas l'enveloppe commune (document « à plat » + `__op`, `__ts_ms`).

Observabilité (`src/EventListener/TelemetrySubscriber.php`) :

| | |
|---|---|
| Métriques (`/metrics`) | `http_requests_total{method, handler, status}`, `http_request_duration_seconds{method, handler}` : mêmes noms et labels que les services Python ; `service` est ajouté par Prometheus. Stockage Redis (promphp). |
| Traces | SDK OpenTelemetry, export OTLP/HTTP vers `OTLP_ENDPOINT` (le port gRPC 4317 est remplacé par 4318, chemin `/v1/traces`). `traceparent` entrant repris, propagé vers Stock et Commandes (`ResilientClient`). |
| Variables facultatives | `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` (URL complète), `OTEL_EXPORTER_OTLP_PROTOCOL` (`http/protobuf` par défaut, ou `http/json`), `OTEL_SDK_DISABLED=true` |
| Logs | une ligne JSON par événement sur stdout (`JsonLogFormatter`), `trace_id` du span courant ; refus d'accès en `category="audit"` |

## 5. Flux de données et interactions

Création d'un produit depuis le front :

```mermaid
sequenceDiagram
  participant F as Front
  participant T as Traefik
  participant C as catalog
  participant A as auth
  participant R as Redis
  participant M as MongoDB
  participant I as inventory
  F->>T: POST /v1/catalog/graphql (createProduct, Bearer)
  T->>A: GET /v1/auth/verify (ForwardAuth)
  T->>C: requête transmise
  C->>C: JwtVerifier::verify (clé publique)
  C->>C: SchemaFactory : @auth ADMIN, CATALOG_MANAGER
  C->>C: AttributeTemplates::validate
  C->>R: GET svc-token:catalog (jeton demandé à ce moment seulement)
  alt jeton absent du cache
    C->>A: POST /v1/auth/token (svc-catalog)
    C->>R: SETEX svc-token:catalog
  end
  C->>M: counters.findOneAndUpdate (WS-0000xx)
  C->>M: products.insertOne (version 1)
  C->>I: PUT /v1/inventory/WS-0000xx (stock initial)
  C->>M: products.findOne
  C-->>F: {data: {createProduct: {product}}}
  M-->>M: change stream → Debezium → watchstore.catalog.v1
```

Étapes de transformation d'une donnée produit :

1. **Entrée** : saisie GraphQL en camelCase et enums en majuscules (`AUTOMATIQUE`, `HOMME`).
2. **Stockage** : `ProductDocument` (appelé par `Resolvers::create`) écrit en snake_case, enums en
   minuscules (images comprises : `{object_key, role}`), prix en centimes, `launch_date` en date BSON,
   `currency = EUR`, `status = active`, sans champ facultatif à `null` ; le dépôt ajoute `created_at`,
   `updated_at`, `version = 1`, `promotion = null`.
3. **Restitution** : les résolveurs du type `Product` remettent les enums en majuscules, formatent les
   dates en ISO 8601 et les montants en `Money`, calculent `currentPrice`, lisent le stock dans Inventory et
   signent les URL d'images.
4. **Diffusion** : Debezium publie le document complet dans Kafka ; le lake le recopie en zone raw, puis
   `extract_reference.py` en fait `curated/dim_products`.

Lecture du prix par la Saga : Orders envoie
`query($ids:[ID!]!){ productsByIds(productIds:$ids){ productId name status currentPrice { cents } } }`
avec le jeton `svc-orders` ; un produit absent ou non `ACTIVE` fait échouer la commande (409 côté Orders).

## 6. Démarrage et exécution

Prérequis : `make init` (crée `.env` et `secrets/jwt_public.pem`), MongoDB initialisé en replica set
(`data/databases/mongo/init/`), Redis. Le service fait partie du **socle**.

```bash
make up                                   # socle complet, dont catalog et seed-catalog
docker compose up -d --build catalog      # (re)construire et relancer le service seul
make restart s=catalog                    # même chose via le Makefile
make logs s=catalog                       # logs du conteneur
make seed                                 # rejoue seed-catalog (34 montres, upsert sur product_id)
```

Tests et analyse statique, depuis `services/catalog-service` (PHP 8.3 avec les extensions `mongodb` et `redis`) :

```bash
composer install
vendor/bin/phpunit tests     # les tests lisent directement contracts/
vendor/bin/phpstan analyse src --level=6   # ou : composer stan
```

La CI (`.github/workflows/ci.yml`, job `php`) lance les mêmes commandes dès que `services/catalog-service/**`,
`libs/php/**`, `contracts/**` ou `data/databases/mongo/seed/**` change.

Image : `services/catalog-service` (FrankenPHP). Le contrat GraphQL et les gabarits sont copiés sous `/contracts`.

| Variable | Rôle | Défaut / source |
|---|---|---|
| `SERVICE_NAME` | nom du service dans les traces | `catalog` (compose) |
| `APP_SECRET` | secret Symfony | `CATALOG_APP_SECRET` du `.env` (`CHANGE_ME` dans `.env.example`) |
| `MONGO_URI` | connexion MongoDB | `mongodb://svc_catalog:${MONGO_CATALOG_PWD}@mongo:27017/?replicaSet=rs0&authSource=admin` |
| `REDIS_HOST` | hôte Redis (port 6379) | `redis` |
| `JWT_PUBLIC_KEY_PATH` | clé publique de vérification des JWT | `/run/secrets/jwt_public.pem` (montée depuis `secrets/`) |
| `AUTH_URL` | Auth, pour le jeton de service | `http://auth:8000` |
| `SVC_CATALOG_API_KEY` | clé du compte technique `svc-catalog` | `.env` (`CHANGE_ME` dans `.env.example`) |
| `INVENTORY_URL` | service Stock | `http://inventory:8000` |
| `ORDERS_URL` | service Commandes | `http://orders:8000` |
| `MEDIA_PUBLIC_ENDPOINT` | adresse MinIO vue par le navigateur, utilisée pour signer les URL d'images (aucun appel à MinIO, donc pas d'adresse interne) | `http://localhost:${MINIO_API_PORT}` (9000) |
| `MINIO_MEDIA_KEY`, `MINIO_MEDIA_SECRET` | identifiants de signature | `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` |
| `OTLP_ENDPOINT` | collecteur de traces | `otel-collector:4317` (converti en `http://otel-collector:4318/v1/traces`) |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | URL complète des traces (prioritaire) | vide |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` ou `http/json` | `http/protobuf` |
| `OTEL_SDK_DISABLED` | `true` : aucune trace exportée | `false` |
| `CONTRACT_SDL_PATH` | SDL GraphQL | `/contracts/graphql/catalog.v1.graphql` |
| `ATTRIBUTE_TEMPLATES_PATH` | gabarits d'attributs | `/contracts/catalog/attribute_templates.json` |
| `LOG_LEVEL` | niveau minimum des logs (`config/packages/monolog.yaml`, casse indifférente) | `INFO` (`.env.example`) ; `info` si absente ou vide |
| `TZ` | fuseau horaire | `Europe/Paris` |

Aucun port n'est publié sur la machine : on passe par la gateway (`http://localhost:8080/v1/catalog/graphql`).
Sans Inventory, la lecture de `stock` échoue mais les autres champs répondent ; sans Auth (et cache vide),
seuls les champs qui appellent Inventory ou Orders échouent (`DEPENDENCY_UNAVAILABLE`) : une lecture du
catalogue sans `stock` ni `totalAvailable` fonctionne.

## 7. Exemples pratiques

Obtenir un jeton puis lister les montres automatiques (le mot de passe est `DEMO_PASSWORD` du `.env`) :

```bash
TOKEN=$(curl -s http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"catalog_manager@watchstore.local","password":"'"$DEMO_PASSWORD"'"}' | jq -r .access_token)

curl -s http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"query":"{ products(filter:{category: AUTOMATIQUE}, sort: PRICE_DESC, first: 2) { edges { node { productId name currentPrice { formatted } totalAvailable } } pageInfo { hasNextPage endCursor } } }"}'
# {"data":{"products":{"edges":[{"node":{"productId":"WS-0000..","name":"...","currentPrice":{"formatted":"... €"},"totalAvailable":..}}, ...],
#  "pageInfo":{"hasNextPage":true,"endCursor":"V1MtMDAw..."}}}}
```

Sans jeton (HTTP 401) :

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/v1/catalog/graphql -d '{"query":"{ brands }"}'
# 401 (refusé dès Traefik par ForwardAuth)
```

Rôle insuffisant (analyst sur une mutation) :

```json
{"errors":[{"message":"Accès refusé","extensions":{"code":"FORBIDDEN"},"path":["archiveProduct"]}],"data":null}
```

Modifier un prix avec le verrou optimiste :

```graphql
mutation { updateProduct(productId: "WS-000001", input: { priceCents: 129000, expectedVersion: 3 }) {
  product { version price { formatted } } } }
# version périmée : {"errors":[{"message":"Le produit a été modifié entre-temps","extensions":{"code":"VERSION_CONFLICT"}}]}
```

Supprimer un produit déjà commandé :

```graphql
mutation { deleteProduct(productId: "WS-000001") { deleted } }
# {"errors":[{"message":"Produit déjà commandé : archivez-le au lieu de le supprimer","extensions":{"code":"PRODUCT_HAS_ORDERS"}}]}
```

Vérifier directement dans MongoDB (Mongo Express sur http://localhost:8081, ou `mongosh`) :

```bash
docker compose exec mongo mongosh -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --quiet \
  --eval 'db.getSiblingDB("catalog").products.find({status:"active"},{product_id:1,price_cents:1,promotion:1}).limit(3)'
```

Santé et métriques (depuis le réseau Docker, le port 8000 n'est pas publié) :

```bash
docker compose exec catalog php -r 'echo file_get_contents("http://localhost:8000/healthz");'
# {"status":"ok","service":"catalog"}
docker compose exec catalog php -r 'echo file_get_contents("http://localhost:8000/metrics");' | grep http_requests_total
```

| Pour… | Ouvrir |
|---|---|
| ajouter / modifier un champ GraphQL | `contracts/graphql/catalog.v1.graphql` puis `src/Catalog/Resolvers.php` (`map()`) |
| changer une requête MongoDB | `src/Catalog/ProductRepository.php` |
| changer les attributs autorisés par catégorie | `contracts/catalog/attribute_templates.json` |
| comprendre un refus FORBIDDEN | `src/GraphQL/SchemaFactory.php`, `libs/php/watchstore-common/src/JwtVerifier.php` |
| régler timeout / disjoncteur | `config/services.yaml` (arguments de `ResilientClient`), `libs/php/watchstore-common/src/ResilientClient.php` |
| traces et métriques | `src/EventListener/TelemetrySubscriber.php`, `src/Infra/` |

## 8. Guide de navigation et de maintenance

- **Nouveau champ ou nouvelle opération** : modifier d'abord le contrat (règle « contrats d'abord ») ;
  la CI détecte un changement incompatible (`graphql-inspector diff`). Ajouter ensuite le résolveur dans
  `Resolvers::map()` sous le bon type ; un champ sans résolveur explicite lit la clé de même nom dans le
  document. Protéger le champ par `@auth(roles: [...])` dans le contrat, pas en PHP.
- **Nouvelle catégorie de montre** : enum `Category` + type d'attributs + union dans le contrat, gabarit
  dans `attribute_templates.json`, entrée dans `Resolvers::UNION`, et le validateur `$jsonSchema` de
  `data/databases/mongo/init/01_catalog_collection.js`.
- **Nouvel appel sortant** : déclarer un `ResilientClient` dans `config/services.yaml`, l'injecter dans
  `Resolvers` ; vérifier que le compte `svc-catalog` a le scope voulu (`services/auth-service/app/seed.py`).
- **Logs** : `make logs s=catalog`, ou Grafana → Explore → Loki `{service="catalog"}` (profil `obs`),
  ou `GET /v1/logs/search?service=catalog` (admin). Traces : Jaeger, service `catalog`.
- **Métriques** : tableau Grafana « Santé des services » ; règle `service:error_ratio:5m`.
- Après toute modification du code : `make restart s=catalog` (l'image copie le code, pas de volume monté).

Erreurs fréquentes et pièges :

- `Internal server error` dans `errors[]` : exception non métier (Mongo, Inventory injoignable, circuit
  ouvert) ; le détail est dans les logs du conteneur. `DEPENDENCY_UNAVAILABLE` : jeton de service
  introuvable (Auth arrêté ou `SVC_CATALOG_API_KEY` erronée, voir `make logs s=auth`).
- Erreur de validation MongoDB à l'écriture : le validateur `$jsonSchema` est strict (`validationLevel:
  strict`) ; tout champ ajouté au document doit y être prévu.
- La construction de l'image peut échouer sur `pecl.php.net` sous Docker Desktop : voir docs/FLUX.md,
  section Dépannage (builder `watchstore-dns`).
- Le schéma est reconstruit à chaque requête : une modification du contrat demande seulement de
  reconstruire l'image (le fichier est copié dans `/contracts`).
- `/healthz` et `/metrics` ne sont ni tracés ni comptés ; une route inconnue est comptée avec `handler="none"`.

## 9. Image Docker

`services/catalog-service/Dockerfile` construit l'image `watchstore/catalog:dev` (contexte = racine du dépôt,
argument `SERVICE_DIR=services/catalog-service`). Elle repose sur FrankenPHP : serveur web Caddy et PHP dans un seul
processus, à l'écoute du port 8000 comme tous les services. Un service créé par `make new-service LANG=php` reçoit
une copie de cette recette (`scripts/templates/php/Dockerfile`).

```mermaid
flowchart LR
  LIB["libs/php/watchstore-common"] --> IMG["services/catalog-service/Dockerfile"]
  SV["composer.json, src/, config/, public/"] --> IMG
  CON["contracts/ (SDL GraphQL, gabarits)"] --> IMG
  IMG --> C["conteneur catalog :8000"]
```

| Élément | Détail |
|---|---|
| Base | `dunglas/frankenphp:${PHP_FRANKENPHP_VERSION}` (défaut `1-php8.3`) |
| Extensions | `mongodb redis pdo_pgsql opcache zip intl` (`install-php-extensions`) |
| Dépendances | Composer 2 ; `libs/php` copié dans `/libs/php` ; le chemin `../../libs/php` du `composer.json` est réécrit en `/libs/php` (`sed`) avant `composer install --no-dev --prefer-dist --optimize-autoloader` |
| Contrats | `contracts/` copié dans `/contracts` : le SDL GraphQL est lu tel quel |
| Exécution | `ENV SERVER_NAME=:8000 APP_ENV=prod` ; dossier `var/` inscriptible ; `HEALTHCHECK` par `php -r` sur `http://localhost:8000/healthz` (10 s, 5 essais) |

```bash
make build s=catalog && make restart s=catalog
docker compose exec catalog php -m | grep -E 'mongodb|redis'      # extensions présentes
```

Docker Desktop sous Linux : si `install-php-extensions` ne résout pas `pecl.php.net`, créer le builder
`watchstore-dns` (le `Makefile` le détecte et exporte `BUILDX_BUILDER`) ; voir `docs/FLUX.md`, section 15.
Nouvelle extension PHP : ligne `install-php-extensions` du Dockerfile ; nouvelle dépendance : `composer.json`.

---
Liens : [README racine](../../README.md) · [services](../README.md) · [config](config/README.md) ·
[config/packages](config/packages/README.md) · [public](public/README.md) · [src](src/README.md) ·
[src/Catalog](src/Catalog/README.md) · [src/Controller](src/Controller/README.md) ·
[src/EventListener](src/EventListener/README.md) · [src/GraphQL](src/GraphQL/README.md) ·
[src/Infra](src/Infra/README.md) · [tests/Unit](tests/Unit/README.md) ·
[libs/php/watchstore-common](../../libs/php/watchstore-common/README.md)
