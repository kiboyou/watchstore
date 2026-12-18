# services/catalog-service/src : code de l'application (espace de noms `App\`)

## 1. Présentation et rôle

Tout le code PHP du service catalog, chargé en PSR-4 sous l'espace de noms `App\` (`composer.json`).
Il est découpé par responsabilité : routes HTTP, construction du schéma GraphQL, logique métier et accès
MongoDB, écouteurs du noyau, infrastructure technique (jeton de service, traces, métriques).
Les briques transverses (JWT, logs JSON, client HTTP résilient) viennent de `libs/php/watchstore-common`
(espace de noms `WatchStore\Common\`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart TB
  IDX["public/index.php"] --> K["Kernel.php"]
  K --> CTRL["Controller/<br/>GraphQLController, OpsController"]
  K --> EVT["EventListener/<br/>TelemetrySubscriber, AccessDeniedListener"]
  CTRL --> GQL["GraphQL/<br/>SchemaFactory, ClientError"]
  GQL --> CAT["Catalog/<br/>Resolvers, ProductRepository,<br/>AttributeTemplates, MediaUrls"]
  CTRL --> INFRA["Infra/<br/>ServiceToken, Tracing, HttpMetrics"]
  EVT --> INFRA
  CAT -->|"MongoDB"| MONGO[("catalog.products")]
  CAT -->|"HTTP (ResilientClient)"| SVC["inventory, orders"]
  INFRA -->|"HTTP"| AUTH["auth"]
  INFRA -->|"Redis, OTLP/HTTP"| EXT[("Redis, otel-collector")]
  LIB["libs/php/watchstore-common"] -.-> CTRL & GQL & CAT
```

Entrant : requêtes HTTP transmises par le noyau. Sortant : MongoDB, Redis, Auth, Inventory, Orders,
MinIO (signature locale), collecteur OpenTelemetry.

## 3. Structure détaillée

```
src/
├── Kernel.php
├── Catalog/
│   ├── AttributeTemplates.php
│   ├── MediaUrls.php
│   ├── ProductRepository.php
│   └── Resolvers.php
├── Controller/
│   ├── GraphQLController.php
│   └── OpsController.php
├── EventListener/
│   ├── AccessDeniedListener.php
│   └── TelemetrySubscriber.php
├── GraphQL/
│   ├── ClientError.php
│   └── SchemaFactory.php
└── Infra/
    ├── HttpMetrics.php
    ├── ServiceToken.php
    └── Tracing.php
```

| Fichier / dossier | Rôle |
|---|---|
| `Kernel.php` | Noyau Symfony minimal (`MicroKernelTrait`), créé par `public/index.php`. |
| `Catalog/` | Métier : résolveurs GraphQL, accès MongoDB, gabarits d'attributs, URL d'images. [README](Catalog/README.md) |
| `Controller/` | Routes HTTP : `POST /v1/catalog/graphql`, `GET /healthz`, `GET /metrics`. [README](Controller/README.md) |
| `EventListener/` | Traces et métriques de chaque requête, conversion des refus d'accès. [README](EventListener/README.md) |
| `GraphQL/` | Schéma construit depuis le contrat, contrôle `@auth` par champ, erreurs client. [README](GraphQL/README.md) |
| `Infra/` | Jeton du compte technique, fabrique OpenTelemetry, métriques Prometheus. [README](Infra/README.md) |

## 4. Fonctionnement technique et fonctionnel

- **Contract-first** : aucun type GraphQL n'est écrit en PHP ; `SchemaFactory` charge le SDL du contrat
  et y branche les résolveurs de `Resolvers::map()` (ADR-016).
- **Sécurité en deux temps** : jeton vérifié dans `GraphQLController` (401), rôles contrôlés champ par champ
  dans `SchemaFactory` (`FORBIDDEN`).
- **État partagé dans Redis** (PHP ne garde rien entre deux requêtes) : jeton de service, disjoncteur,
  métriques.
- **Pas de Kafka** : les événements catalogue sont produits par Debezium à partir du change stream MongoDB.
- Toutes les classes sont autowirées (`config/services.yaml`), sauf `Kernel.php`.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant TS as TelemetrySubscriber
  participant GC as GraphQLController
  participant ST as ServiceToken
  participant SF as SchemaFactory
  participant R as Resolvers
  participant PR as ProductRepository
  TS->>TS: kernel.request : span SERVER
  GC->>GC: JwtVerifier::verify → Principal
  GC->>ST: get() (Redis ou Auth)
  GC->>SF: build() depuis le SDL
  SF->>R: résolveur du champ (après requireRole)
  R->>PR: lecture / écriture MongoDB
  R-->>GC: données
  GC-->>TS: réponse JSON
  TS->>TS: kernel.terminate : export du span, métriques Redis
```

## 6. Démarrage et exécution

Le code est copié dans l'image ; démarrage avec `make up` ou `docker compose up -d --build catalog`.
Analyse statique (CI, niveau 6) et tests, depuis `services/catalog-service` :

```bash
composer install
vendor/bin/phpstan analyse src --level=6
vendor/bin/phpunit tests
```

Variables d'environnement : voir le [README du service](../README.md#6-démarrage-et-exécution) ; elles sont
câblées dans `config/services.yaml`, sauf `AUTH_URL`, `SVC_CATALOG_API_KEY` (lues par `Infra/ServiceToken.php`)
et `MEDIA_PUBLIC_ENDPOINT`, `MINIO_MEDIA_KEY`, `MINIO_MEDIA_SECRET` (lues par `Catalog/MediaUrls.php`) via `getenv()`.

## 7. Exemples pratiques

| Pour… | Ouvrir |
|---|---|
| ajouter un résolveur | `Catalog/Resolvers.php` (`map()`) |
| ajouter une requête MongoDB | `Catalog/ProductRepository.php` |
| ajouter une route HTTP non GraphQL | `Controller/` (attribut `#[Route]`) |
| comprendre un `FORBIDDEN` | `GraphQL/SchemaFactory.php` |
| comprendre un 401 | `Controller/GraphQLController.php` puis `libs/php/watchstore-common/src/JwtVerifier.php` |
| changer les seaux de l'histogramme | `Infra/HttpMetrics.php` (`BUCKETS`) |

## 8. Guide de navigation et de maintenance

- Respecter PHPStan niveau 6 : types de tableaux en `@param` / `@return` (`array<string, mixed>`, `list<…>`).
- Une erreur montrée au client doit être une `GraphQL\ClientError` avec un code stable ; toute autre
  exception devient « Internal server error ».
- Logs : `make logs s=catalog` ; traces : Jaeger (profil `obs`), service `catalog`.

Liens : [README parent](../README.md) · [Catalog](Catalog/README.md) · [Controller](Controller/README.md) ·
[EventListener](EventListener/README.md) · [GraphQL](GraphQL/README.md) · [Infra](Infra/README.md)
