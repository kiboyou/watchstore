# contracts/graphql/ : contrat GraphQL du catalogue

## 1. Présentation et rôle

`catalog.v1.graphql` est le schéma SDL (Schema Definition Language) de l'API GraphQL du **Catalogue** de montres,
exposée sur `POST /v1/catalog/graphql` derrière Traefik. Il décrit les types (produit, prix, images, attributs par
catégorie, promotion, stock par entrepôt), les requêtes, les mutations et, pour chaque champ sensible, les rôles
autorisés via la directive `@auth`.

Particularité (ADR-016) : le service PHP **charge ce fichier tel quel** pour construire son serveur GraphQL ; aucun
type n'est redéclaré en PHP. Modifier ce fichier modifie donc directement l'API.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  G["contracts/graphql/<br/>catalog.v1.graphql"]
  G -->|"copié sous /contracts<br/>CONTRACT_SDL_PATH"| SF["services/catalog-service<br/>SchemaFactory.php + Resolvers.php"]
  SF --> M[("MongoDB<br/>catalog.products")]
  SF -->|"REST stock (svc-catalog)"| INV["Inventory"]
  FE["Front SolidJS<br/>src/api/client.ts gql()"] -->|"POST /v1/catalog/graphql<br/>via Traefik"| SF
  ORD["Orders saga.py<br/>productsByIds"] -->|"http://catalog:8000"| SF
  GEN["traffic-generator<br/>products"] -->|"via Traefik"| SF
  G -->|"SDL en description"| SW["Swagger UI<br/>merge_contracts.py"]
  CI["CI : build_schema<br/>+ graphql-inspector diff"] -.-> G
```

- **Entrant** : le service Catalogue (chargement), Swagger UI (`gateway/swagger/merge_contracts.py` l'ajoute comme
  `POST /catalog/graphql`), la CI.
- **Appelants de l'API décrite** : front (requêtes écrites à la main, `ui/console/src/api/client.ts` ; pas de types
  générés pour GraphQL), Orders (`services/orders-service/app/saga.py`, `productsByIds`), générateur de trafic (`products`).
- **Protocole** : GraphQL sur HTTP POST, jeton JWT `Authorization: Bearer`.

## 3. Structure détaillée

```
contracts/graphql/
├── README.md
└── catalog.v1.graphql
```

| Fichier | Rôle |
|---|---|
| `catalog.v1.graphql` | Schéma SDL v1. Contient un en-tête de commentaires `#` (rôle, implémentation, appelants, contrôles CI). Non généré. |

Contenu du schéma :

| Élément | Détail |
|---|---|
| Directive | `@auth(roles: [Role!]!) on FIELD_DEFINITION` |
| Enums | `Role` (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS, SERVICE_ACCOUNT), `Category` (AUTOMATIQUE, QUARTZ, CONNECTEE, BRACELET), `Gender`, `ProductStatus` (ACTIVE, INACTIVE), `ImageRole`, `ProductSort` |
| Scalaires | `DateTime`, `JSON` |
| Types | `Money` (cents, currency, formatted), `ProductImage`, `AutomaticAttributes`, `QuartzAttributes`, `SmartAttributes`, `StrapAttributes` (union `ProductAttributes`), `Promotion`, `StockByWarehouse`, `Product`, pagination Relay (`ProductConnection`, `ProductEdge`, `PageInfo`), `ProductPayload`, `DeletePayload`, `LaunchBlackFridayPayload` |
| Entrées | `ProductFilter`, `ImageInput`, `CreateProductInput`, `InitialStockInput`, `UpdateProductInput`, `LaunchBlackFridayInput` |

Requêtes et mutations (rôles issus de `@auth`) :

| Opération | Rôles | Usage |
|---|---|---|
| `product(productId)` | les cinq rôles | fiche produit |
| `products(filter, sort = NEWEST, first = 20, after)` | les cinq rôles | liste paginée par curseur (keyset, curseur valable pour son tri), filtres catégorie, marque, statut (ACTIVE par défaut), prix, recherche texte ; `NEWEST` = plus récents d'abord, `RELEVANCE` = score texte si `search` ; `totalCount` = total filtré |
| `productsByIds(productIds)` | ADMIN, SERVICE_ACCOUNT | lecture groupée des prix par Orders pendant la Saga |
| `brands` | ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS | liste des marques |
| `createProduct`, `updateProduct`, `archiveProduct`, `restoreProduct`, `deleteProduct` | ADMIN, CATALOG_MANAGER | gestion du catalogue |
| `launchBlackFriday(input)` | ADMIN, CATALOG_MANAGER | promotion groupée (1 à 90 %, au moins un critère de sélection) |
| Champs `Product.stock`, `Product.totalAvailable` | ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS | stock lu auprès d'Inventory (un appel par produit et par requête, partagé par les deux champs) |

## 4. Fonctionnement technique et fonctionnel

- `services/catalog-service/src/GraphQL/SchemaFactory.php` lit le SDL (`CONTRACT_SDL_PATH`), le construit avec graphql-php et
  applique `@auth` **à chaque champ** : un rôle absent produit une erreur GraphQL `FORBIDDEN` ; un jeton absent ou
  invalide, `UNAUTHENTICATED` (HTTP 401 côté contrôleur).
- `services/catalog-service/src/Catalog/Resolvers.php` contient un résolveur par champ. Les attributs d'une montre sont
  vérifiés par le gabarit de sa catégorie (`contracts/catalog/attribute_templates.json`).
- Codes d'erreur (`extensions.code`) déclarés en tête : `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`,
  `VALIDATION_FAILED`, `PRODUCT_HAS_ORDERS` (suppression refusée si le produit a déjà été commandé : appel
  `GET /v1/order-lines/exists` à Orders ; il faut archiver), `VERSION_CONFLICT` (verrou optimiste sur `version`),
  `DEPENDENCY_UNAVAILABLE` (jeton de service introuvable, Auth injoignable : seulement sur les champs qui
  appellent Inventory ou Orders). Un curseur `after` illisible ou d'un autre tri donne `VALIDATION_FAILED`.
- `ProductImage.url(width)` : URL présignée de l'image d'origine ; `width` est accepté mais ignoré.
- `currentPrice` applique la promotion seulement entre `startsAt` et `endsAt`.
- **Commentaires** : les ajouts de documentation se font en `#`. Les chaînes `"..."` / `"""..."""` déjà présentes sont
  des descriptions du schéma (visibles par introspection) : en ajouter change le schéma exposé.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant O as Orders (Saga)
  participant C as Catalog (PHP)
  participant M as MongoDB
  O->>C: POST /v1/catalog/graphql { productsByIds(productIds: [...]) } (jeton svc-orders)
  C->>C: @auth : ADMIN ou SERVICE_ACCOUNT ?
  C->>M: find products
  M-->>C: documents
  C-->>O: data.productsByIds[] (productId, name, status, currentPrice.cents)
```

## 6. Démarrage et exécution

Rien à lancer : le fichier est copié dans l'image du catalogue (`services/catalog-service`, `COPY contracts /contracts`).
Après modification : `make restart s=catalog`, puis `make up` (ou `docker compose up -d --build swagger-ui`) pour
la documentation fusionnée.

| Variable | Rôle | Défaut |
|---|---|---|
| `CONTRACT_SDL_PATH` | Chemin du SDL dans le conteneur catalogue (`services/catalog-service/config/services.yaml`) | `/contracts/graphql/catalog.v1.graphql` |
| `GATEWAY_PORT` | Port de la gateway qui publie `/v1/catalog/graphql` | `8080` |

## 7. Exemples pratiques

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"catalog_manager@watchstore.local","password":"<DEMO_PASSWORD>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

# Lister 3 montres automatiques actives, triées par prix croissant
curl -s http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"{ products(filter:{category:AUTOMATIQUE}, sort:PRICE_ASC, first:3){ totalCount edges{ node{ productId name currentPrice{ formatted } } } } }"}'
# {"data":{"products":{"totalCount":…,"edges":[{"node":{"productId":"WS-…","name":"…","currentPrice":{"formatted":"… €"}}}, …]}}}

# Le même appel avec un compte analyst sur une mutation renvoie errors[0].extensions.code = "FORBIDDEN"

# Valider le schéma localement (comme la CI)
python3 -c "from graphql import build_schema; build_schema(open('contracts/graphql/catalog.v1.graphql').read()); print('OK')"
```

| Je cherche… | Fichier |
|---|---|
| Les rôles d'un champ | `catalog.v1.graphql`, directive `@auth` |
| Le code d'un résolveur | `services/catalog-service/src/Catalog/Resolvers.php` |
| L'application de `@auth` | `services/catalog-service/src/GraphQL/SchemaFactory.php` |
| Les requêtes du front | `ui/console/src/api/client.ts` |

## 8. Guide de navigation et de maintenance

- **Ajouter un champ ou une requête** : déclarer ici avec son `@auth`, écrire le résolveur dans `Resolvers.php`,
  mettre à jour la requête du front ; documenter le droit dans `docs/security/rbac_matrix.md`.
- **Compatibilité** : sur une pull request, la CI lance `npx @graphql-inspector/cli diff` entre la branche cible et la
  PR : retirer un champ, rendre un argument obligatoire ou changer un type est signalé comme rupture. Changement
  incompatible : créer `catalog.v2.graphql`.
- **Erreurs fréquentes** : `build_schema` échoue (syntaxe SDL) dans `ci/validate_contracts.py` ; le catalogue
  ne démarre plus si le SDL est invalide (`docker compose logs catalog`).
- **Logs** : `docker compose logs catalog`, Grafana/Loki `{service="catalog"}`, nom d'opération GraphQL visible dans
  Jaeger (`graphql.operation.name`).

---
Liens : [README parent](../README.md)
