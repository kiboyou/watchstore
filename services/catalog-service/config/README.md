# services/catalog-service/config : configuration Symfony du catalogue

## 1. Présentation et rôle

Ce dossier contient toute la configuration Symfony du service catalog : bundles chargés, routes et
conteneur d'injection de dépendances. C'est ici que les variables d'environnement posées par
`services/catalog-service/compose.yaml` sont reliées aux classes de `src/` (MongoDB, Redis, JWT, clients HTTP
résilients vers Inventory et Orders, OpenTelemetry, chemins des fichiers de contrat).
Il n'y a pas de `.env` : `composer.json` désactive son chargement (`extra.runtime.disable_dotenv`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ENV["Variables d'environnement<br/>services/catalog-service/compose.yaml"] --> CFG["config/<br/>services.yaml, routes.yaml,<br/>bundles.php, packages/"]
  K["src/Kernel.php<br/>MicroKernelTrait"] -->|"charge"| CFG
  CFG -->|"câble"| SRC["src/ (App\\)"]
  CFG -->|"câble"| LIB["libs/php/watchstore-common<br/>JwtVerifier, ResilientClient, JsonLogFormatter"]
  CFG -->|"chemins"| CONTRACTS["/contracts<br/>catalog.v1.graphql, attribute_templates.json"]
  CFG -->|"connexions"| EXT[("MongoDB, Redis,<br/>Inventory, Orders, otel-collector")]
```

Entrant : le noyau (`App\Kernel`) lit ces fichiers au démarrage (configuration compilée dans `var/cache`).
Sortant : aucun protocole direct ; la configuration décrit les connexions MongoDB, Redis (TCP 6379),
HTTP (Inventory, Orders) et OTLP/HTTP utilisées par les services instanciés.

## 3. Structure détaillée

```
config/
├── bundles.php        bundles activés
├── routes.yaml        routes lues dans les attributs des contrôleurs
├── services.yaml      paramètres et services (injection de dépendances)
└── packages/
    ├── framework.yaml
    └── monolog.yaml
```

| Fichier | Rôle |
|---|---|
| `bundles.php` | Active `FrameworkBundle` et `MonologBundle` dans tous les environnements. Pas de `SecurityBundle` : le JWT est vérifié par le code. |
| `routes.yaml` | Importe les routes déclarées par `#[Route]` dans `src/Controller/` : `POST /v1/catalog/graphql`, `GET /healthz`, `GET /metrics`. |
| `services.yaml` | **Configuration principale** : autowiring de `src/` (sauf `Kernel.php`), paramètres `contract_sdl_path` et `templates_path`, connexion `Redis`, registre Prometheus sur Redis, `TracerProviderInterface` (fabrique `App\Infra\Tracing`), `MongoDB\Client`, `JwtVerifier` (clé lue dans le fichier `JWT_PUBLIC_KEY_PATH`), `app.client.inventory` et `app.client.orders` (`ResilientClient`), arguments de `Resolvers`, `SchemaFactory`, `AttributeTemplates`, `JsonLogFormatter('catalog')`. |
| `packages/` | Réglages des bundles : [packages/README.md](packages/README.md). |

## 4. Fonctionnement technique et fonctionnel

- `services.yaml` déclare des valeurs par défaut pour les variables facultatives (`env(CONTRACT_SDL_PATH)`,
  `env(ATTRIBUTE_TEMPLATES_PATH)`, `env(SERVICE_NAME)`, `env(OTLP_ENDPOINT)`, `env(OTEL_*)`) et le paramètre
  `log_level_default` (`info`, utilisé par `packages/monolog.yaml` si `LOG_LEVEL` est absente ou vide) : le
  service démarre même si elles sont absentes.
- `%env(file:JWT_PUBLIC_KEY_PATH)%` lit le **contenu** du fichier PEM monté (`/run/secrets/jwt_public.pem`).
- Une seule connexion `Redis` (service `Redis`, `connect(REDIS_HOST, 6379)`) sert à trois usages : métriques
  promphp, état du disjoncteur Ganesha, cache du jeton `svc-catalog`.
- Le registre Prometheus est créé sans les métriques par défaut (`false`) pour éviter une écriture Redis
  de plus à chaque requête.
- Les deux `ResilientClient` gardent les réglages par défaut de la bibliothèque (timeout 2 s, 2 retries,
  5 appels minimum, demi-ouverture après 15 s) ; pour les changer, ajouter des arguments ici.

## 5. Flux de données et interactions

1. FrankenPHP reçoit la requête, `public/index.php` crée `App\Kernel`.
2. Le noyau charge `bundles.php`, `packages/*.yaml`, `services.yaml` et `routes.yaml` (compilés dans `var/cache`).
3. Le routeur associe le chemin à un contrôleur ; le conteneur instancie les services demandés à partir
   de `services.yaml`, avec les valeurs d'environnement.
4. Les services ainsi câblés parlent à MongoDB, Redis, Inventory, Orders, Auth et au collecteur OTLP.

## 6. Démarrage et exécution

Pas de commande propre : la configuration est copiée dans l'image par `services/catalog-service/Dockerfile`
(`COPY services/catalog-service/ ./`). Après modification : `make restart s=catalog`.

| Variable | Rôle | Défaut |
|---|---|---|
| `APP_SECRET` | secret Symfony (`framework.yaml`) | `CATALOG_APP_SECRET` du `.env` |
| `MONGO_URI` | `MongoDB\Client` | URI `svc_catalog@mongo:27017`, replica set `rs0` (compose) |
| `REDIS_HOST` | connexion Redis | `redis` |
| `JWT_PUBLIC_KEY_PATH` | fichier de la clé publique | `/run/secrets/jwt_public.pem` |
| `INVENTORY_URL`, `ORDERS_URL` | URL de base des `ResilientClient` | `http://inventory:8000`, `http://orders:8000` |
| `CONTRACT_SDL_PATH` | SDL GraphQL | `/contracts/graphql/catalog.v1.graphql` |
| `ATTRIBUTE_TEMPLATES_PATH` | gabarits d'attributs | `/contracts/catalog/attribute_templates.json` |
| `SERVICE_NAME` | nom dans les traces | `catalog` |
| `OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, `OTEL_EXPORTER_OTLP_PROTOCOL`, `OTEL_SDK_DISABLED` | export des traces | `''`, `''`, `http/protobuf`, `false` |

## 7. Exemples pratiques

Vérifier les routes déclarées et la configuration chargée dans le conteneur en marche :

```bash
docker compose exec catalog php -r 'echo file_get_contents("http://localhost:8000/healthz");'
# {"status":"ok","service":"catalog"}
docker compose exec catalog printenv MONGO_URI INVENTORY_URL ORDERS_URL REDIS_HOST
docker compose exec catalog ls /contracts/graphql /contracts/catalog   # fichiers lus par SchemaFactory et AttributeTemplates
```

Utiliser un autre fichier de contrat pour un essai local : définir `CONTRACT_SDL_PATH=/chemin/vers/test.graphql`
dans l'environnement du conteneur.

| Pour… | Ouvrir |
|---|---|
| changer l'URL ou les réglages d'un appel sortant | `services.yaml` (`app.client.*`) |
| ajouter une dépendance injectée par son nom | `services.yaml` (bloc de la classe) |
| changer le format ou le niveau des logs | `packages/monolog.yaml` |

## 8. Guide de navigation et de maintenance

- Une nouvelle classe dans `src/` est autowirée sans rien ajouter ; on ne déclare ici que les arguments
  scalaires (chemins, URL) ou les services nommés.
- Une nouvelle variable d'environnement : la déclarer dans `.env.example`, la poser dans
  `services/catalog-service/compose.yaml`, puis la lire ici avec `%env(...)%` (et une valeur par défaut si facultative).
- Piège : une variable `%env(...)%` sans défaut et absente de l'environnement fait échouer la requête
  (`EnvNotFoundException`) ; voir `make logs s=catalog`.
- Piège : la configuration est copiée dans l'image (aucun volume monté) et compilée dans `var/cache` au premier
  appel ; toute modification demande une reconstruction de l'image.

Liens : [README parent](../README.md) · [packages](packages/README.md)
