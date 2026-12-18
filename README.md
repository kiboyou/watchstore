# WatchStore

Plateforme data de bout en bout pour un horloger en ligne : projet final du Bloc 1 du
Mastère Spécialisé Data & Generative AI Engineering (sujet « Market »).
Microservices polyglottes dans un monorepo, découpés selon le cours « découpage microservices » (Market), lancés par
**un seul Docker Compose**.

Sommaire : [1. Présentation](#1-présentation-et-rôle) · [2. Architecture](#2-positionnement-dans-larchitecture) ·
[3. Structure](#3-structure-détaillée) · [4. Fonctionnement](#4-fonctionnement-technique-et-fonctionnel) ·
[5. Flux de données](#5-flux-de-données-et-interactions) · [6. Démarrer](#6-démarrage-et-exécution) ·
[7. Exemples](#7-exemples-pratiques) · [8. Navigation, maintenance et carte de la documentation](#8-guide-de-navigation-et-de-maintenance)

## 1. Présentation et rôle

| Brique                                                                                                                   | Langage                               | Où                                                                               |
| ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------- | --------------------------------------------------------------------------------- |
| Commandes (Saga), Stock, Paiement (simulé ou Stripe en mode test), Auth, Logs, Boutique (API `shop`)                  | Python (FastAPI)                      | `services/<nom>-service/`                                                       |
| Catalogue (GraphQL sur MongoDB)                                                                                          | PHP (Symfony, FrankenPHP)             | `services/catalog-service/`                                                     |
| API Dashboard (KPI, alertes SSE, santé)                                                                                 | Python (FastAPI)                      | `data/dashboard-api/`                                                           |
| Temps réel : KPI, rupture, pic de refus de paiement, panier abandonné, entrepôts, pic de commandes, fraude par client | Python (PySpark Structured Streaming) | `data/spark-streaming/`                                                         |
| Lakehouse raw > staging > curated > consumption                                                                          | Python (PySpark, Delta)               | `data/lakehouse/`                                                               |
| Console d'exploitation à 8 onglets (par rôle)                                                                          | TypeScript (SolidJS)                  | `ui/console/`                                                                   |
| Boutique en ligne publique (catalogue, panier, paiement, compte client, suivi)                                           | TypeScript (SolidJS)                  | `ui/storefront/` (+ API `services/shop-service`)                              |
| Assistante du service client (chatbot RAG local : Ollama + pgvector)                                                     | Python (FastAPI)                      | `services/assistant-service/` (profil `assistant`)                            |
| Bases et stockage                                                                                                        |                                       | PostgreSQL, MongoDB, Redis, MinIO (Silo) : `data/databases/`                    |
| Transport                                                                                                                |                                       | Kafka, Debezium (`data/kafka/`), Traefik (`gateway/`)                         |
| Logs et observabilité                                                                                                   |                                       | Fluent Bit, Loki, Prometheus, Grafana, OpenTelemetry, Jaeger : `observability/` |
| Administration                                                                                                           |                                       | pgAdmin, Mongo Express, Swagger UI                                                |

Ce que fait la plateforme : vendre des montres (boutique en ligne publique, catalogue, commandes, stock réparti
sur trois entrepôts, paiement simulé ou Stripe en mode test), publier chaque fait métier comme un événement,
calculer des indicateurs et des alertes en temps réel (dont la détection de fraude par client, qui bloque un client
suspect à la caisse), archiver l'historique dans un lakehouse, et tracer toute l'activité (logs, audit chaîné,
métriques, traces). Dans l'application, l'admin dispose aussi de **Flux & orchestration** (la chaîne en
direct), **Outils** (toutes les consoles en un clic) et **Comptes & accès** (comptes, rôles, permissions). Les
alertes critiques sont sonores.

Ce dossier racine ne contient aucun code métier : il porte les points d'entrée (`Makefile`, `docker-compose.yml`,
`.env.example`), les règles communes (`ruff.toml`, `.editorconfig`, `.pre-commit-config.yaml`, `.gitignore`)
et la documentation d'ensemble.

## 2. Positionnement dans l'architecture

### Un service orchestre, les autres répondent, Kafka relie les données

```mermaid
flowchart LR
  NAV["Navigateur<br/>(console)"] --> GW["Traefik :8080<br/>routage + JWT"]
  CL["Navigateur<br/>(boutique)"] --> SF["storefront :8090"] --> SH["shop"]
  SH --> ORD
  GW --> ORD
  subgraph SVC["services/ (répondent)"]
    ORD["Commandes<br/>orders-service<br/>(orchestre)"]
    STK["Stock<br/>stock-service"]
    PAY["Paiement<br/>payment-service"]
    CAT["Catalogue<br/>catalog-service"]
    AUTH["Auth<br/>auth-service (à part)"]
  end
  ORD -->|"prix (GraphQL)"| CAT
  ORD -->|"réserve, confirme, rend"| STK
  ORD -->|"encaisse"| PAY
  GW -.->|"ForwardAuth"| AUTH
  STK & PAY & ORD -->|"outbox + Debezium"| K[["Kafka<br/>data/kafka"]]
  CAT -->|"change stream"| K
  K --> SS["Spark Streaming<br/>data/spark-streaming"]
  SS -->|"analytics"| DA["API Dashboard<br/>data/dashboard-api"]
  DA -->|"SSE"| NAV
  K --> LH[("Lakehouse MinIO<br/>raw, staging,<br/>curated, consumption")]
```

- **Commandes orchestre** : il appelle le Catalogue (prix), le Stock (réservation) et le Paiement. Les autres services
  ne s'appellent pas pour la Saga : ils répondent.
- **Auth est à part** : Traefik lui fait vérifier chaque jeton (ForwardAuth) ; les services lui demandent leur jeton
  de compte technique.
- **Kafka relie les données** : les services publient leurs faits par l'outbox ; Spark Structured Streaming calcule
  les KPI et les alertes que l'API Dashboard restitue ; le lakehouse archive tout dans MinIO en 4 zones.

| Échange                               | Protocole                                                                                          | Exemple                                                                |
| -------------------------------------- | -------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| Navigateur → services (console)       | HTTP via Traefik (`:8080`), JWT RS256                                                            | `POST /v1/orders`                                                    |
| Navigateur → boutique                 | HTTP sur `:8090` (Nginx du storefront), `/api` relayé vers `shop`, cookie de session client | `POST /api/checkout`                                                 |
| Boutique (shop) → services            | HTTP direct, jeton du compte technique `svc-web`                                                 | Orders `POST /v1/orders`, Dashboard `GET /v1/fraud/customers/{id}` |
| Service → service                     | HTTP direct sur le réseau Docker (`http://<conteneur>:8000`), jeton de compte technique         | Orders → Inventory `POST /v1/reservations`                          |
| Orders → Catalogue                    | GraphQL                                                                                            | `productsByIds`                                                      |
| Services → bases                      | SQL (un schéma et un rôle `svc_<nom>` par service), MongoDB                                    | `orders.orders`, `catalog.products`                                |
| Bases → Kafka                         | CDC Debezium (WAL PostgreSQL, change stream MongoDB)                                               | `watchstore.orders.v1`                                               |
| Kafka → Spark Streaming → PostgreSQL | Kafka `read_committed`, JDBC (upsert par micro-lot)                                              | `analytics.kpi_windows`, `analytics.alerts`                        |
| Dashboard → navigateur                | Server-Sent Events                                                                                 | `GET /v1/dashboard/alerts/stream`                                    |
| Kafka → lake                          | Spark Structured Streaming, Delta sur S3 (MinIO)                                                   | `s3a://watchstore-lake/raw/...`                                      |
| Conteneurs → logs                     | pilote Docker `fluentd` → Fluent Bit → Loki (et Kafka pour l'audit)                            | `watchstore.audit.v1`                                                |

Les noms des conteneurs (et donc des hôtes) n'ont pas changé avec le découpage : `orders`, `inventory`, `payments`,
`catalog`, `auth`, `logs`, `shop`, `dashboard`. Seuls les dossiers portent les nouveaux noms.

### Ce qui change, ce qui ne change pas

| Ce qui change avec le découpage Market                                                                                    | Ce qui ne change pas                                                                                        |
| -------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Les dossiers : `services/<nom>-service/`, `data/`, `gateway/`, `observability/`, `ui/`, `ci/`                  | Les **contrats communs** de `contracts/` (OpenAPI, GraphQL, enveloppe d'événement, format de log) |
| Le code de chaque service est rangé en couches (`routers`, `schemas`, `services`, `clients`, `repositories`...) | Les routes `/v1/...`, les topics `watchstore.<domaine>.v1`, les schémas PostgreSQL                     |
| Le temps réel : Spark Structured Streaming (PySpark), voir [ADR-021](docs/adr/adr-021.md)                                    | Les tables `analytics`, les types d'alerte, les variables `ALERT_*` et leurs défauts                   |
| Chaque service a son propre `Dockerfile`                                                                                 | Les noms des conteneurs, les ports, les comptes et les commandes `make` (sauf `chaos-spark`)            |

Décision : [ADR-022](docs/adr/adr-022.md).

## 3. Structure détaillée

### Arborescence des répertoires

```
docker-compose.yml    inclut le compose.yaml de chaque dossier (aucun service déclaré ici)
.env.example          toutes les variables du projet (versions, ports, secrets à CHANGE_ME)
Makefile              make init · up · up-all · demo · chaos-* · new-service · test
README.md             ce document
contracts/            OpenAPI · GraphQL · événements · logs · gabarits du catalogue (source de vérité)
services/             orders-service · stock-service · payment-service · catalog-service · auth-service · shop-service · logs-service
data/
  kafka/              topics/ · connect/ (Debezium)
  spark/              image Spark commune (lakehouse et streaming)
  spark-streaming/    temps réel PySpark Structured Streaming
  lakehouse/          jobs Delta raw > staging > curated > consumption
  dashboard-api/      API Dashboard (lecture du schéma analytics)
  databases/          postgres · mongo · minio · pgadmin
  cron/               Ofelia : jobs nocturnes
gateway/              traefik · swagger
observability/        prometheus · grafana · loki · fluent-bit · otel
ui/                   console (exploitation) · storefront (boutique en ligne)
ci/                   validate_contracts.py (les workflows restent dans .github/)
docs/                 ADR, schémas, sécurité, logs, lake, streaming, planning, FLUX.md
libs/                 bibliothèque commune Python et PHP (transverse, rien de métier)
tools/                générateur de trafic, scripts de panne, sauvegarde
tests/                e2e (parcours de bout en bout)
scripts/              init-env.sh · new-service.sh · templates/
secrets/              clés générées (ignorées par git)
.github/              CI (workflows/ci.yml), CODEOWNERS, modèles d'issue et de pull request
```

### Structure d'un service

```
services/orders-service/
├── compose.yaml         service Docker « orders » (inclus par docker-compose.yml)
├── Dockerfile           image du service (contexte de build = racine)
├── requirements.txt     dépendances
├── pyproject.toml       configuration pytest
├── app/
│   ├── main.py          point d'entrée : assemble les routers
│   ├── routers/         routes HTTP            (Spring Boot : controller,  Node.js : controllers)
│   ├── schemas/         DTO + contract_models.py généré (dto, dto)
│   ├── services/        règles métier, Saga    (service, services)
│   ├── clients/         appels aux autres services (client, clients)
│   ├── repositories/    accès aux données      (repository, repositories)
│   ├── models/          objets du domaine      (entity, entities)
│   ├── core/            configuration, base de données
│   └── exceptions/      erreurs métier
└── tests/
```

Seules les couches utiles existent dans chaque service (`security/` pour auth, logs et shop, par exemple). Détail et
tableau des équivalences : [services/README.md](services/README.md).

| Fichier racine              | Rôle                                                                                                                                                   |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `README.md`               | Ce document : vue d'ensemble et carte de la documentation                                                                                               |
| `CONTRIBUTING.md`         | Branches, commits, définition de fini                                                                                                                  |
| `Makefile`                | **Point d'entrée** de toutes les commandes (`make help` les liste)                                                                             |
| `docker-compose.yml`      | **Point d'entrée** Docker Compose : uniquement des `include` (repère `# new-service: insérer ici` utilisé par `scripts/new-service.sh`) |
| `.env.example`            | Toutes les variables, par section ; copié en `.env` par `make init` (secrets `CHANGE_ME` remplacés) ; repère `# new-service-env:`            |
| `ruff.toml`               | Règles Python communes (E, F, I, B ; 180 caractères ; exclut les `contract_models.py` générés)                                                   |
| `.editorconfig`           | UTF-8, LF, indentation 4 espaces (2 pour TS/JS/JSON/YAML/CSS/HTML), tabulations dans le `Makefile`                                                    |
| `.pre-commit-config.yaml` | Vérifications avant commit (gitleaks, ruff, YAML/JSON/TOML, contrats, `docker compose config`), installées par `make hooks`                       |
| `.gitignore`              | `.env*` (sauf l'exemple), `secrets/*` (sauf son README), caches et dépendances, outils d'assistance locaux (`.claude/`, `CLAUDE.md`)           |
| `.env` (non versionné)   | Valeurs réelles, généré par `make init`                                                                                                           |

### Fichiers Compose inclus

| Fichier                                                                  | Conteneurs                                                                                         | Profil                      |
| ------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------- | --------------------------- |
| `data/databases/compose.yaml`                                          | `postgres`, `mongo`, `redis`, `minio`, `minio-init`, `pgadmin`, `mongo-express`      | socle                       |
| `gateway/compose.yaml`                                                 | `traefik`, `swagger-ui`                                                                        | socle                       |
| `observability/logging.compose.yaml`                                   | `fluent-bit`, `loki`                                                                           | socle                       |
| `data/kafka/compose.yaml`                                              | `kafka`, `kafka-init`, `kafka-connect`, `connect-init`                                     | `stream`                  |
| `data/spark-streaming/compose.yaml`                                    | `spark-streaming`                                                                                | `stream`                  |
| `data/lakehouse/compose.yaml`                                          | `lake-ingest`, `lake-batch`, `cron`                                                          | `lake`                    |
| `observability/compose.yaml`                                           | `prometheus`, `pushgateway`, `kafka-exporter`, `grafana`, `otel-collector`, `jaeger`   | `obs`                     |
| `tools/compose.yaml`                                                   | `seed-auth`, `seed-catalog` (socle), `traffic-generator` (`demo`), `backup` (`backup`) | socle, `demo`, `backup` |
| `services/*-service/compose.yaml`, `data/dashboard-api/compose.yaml` | `orders`, `inventory`, `payments`, `catalog`, `auth`, `logs`, `shop`, `dashboard`  | socle                       |
| `ui/console/compose.yaml`, `ui/storefront/compose.yaml`              | `frontend`, `storefront`                                                                       | socle                       |
| `services/assistant-service/compose.yaml`                              | `assistant`, `ollama`                                                                          | `assistant`               |

Chaque inclusion utilise `project_directory: .` (tous les chemins partent de la racine) et `env_file: .env` (une
seule source de variables). Aucun réseau n'est déclaré : tous les conteneurs partagent `watchstore_default` et se
joignent par leur nom (`postgres:5432`, `kafka:9092`, `http://auth:8000`).

## 4. Fonctionnement technique et fonctionnel

1. Le navigateur charge la console SolidJS et appelle l'API à la même adresse (`:8080`). Traefik envoie chaque
   préfixe `/v1/...` vers son service, limite le débit et fait vérifier le jeton par Auth (ForwardAuth) ;
   le service revérifie le JWT RS256 avec la clé publique et contrôle le rôle (401, 403).
2. `POST /v1/orders` déclenche la **Saga** orchestrée par Commandes (voir section 5). Clés d'idempotence, retries et
   disjoncteurs protègent chaque appel.
3. Chaque écriture métier ajoute un événement dans la table `outbox` de son schéma, dans la même transaction.
   **Debezium** lit le WAL de PostgreSQL (et le change stream MongoDB du catalogue) et publie dans **Kafka**
   (`watchstore.<domaine>.v1`).
4. **Spark Structured Streaming** (un seul driver PySpark, 7 jobs, 12 requêtes) calcule les KPI à la minute et détecte
   rupture de stock, pic de refus de paiement, panier abandonné, saturation d'entrepôt, pic de commandes et fraude par
   client. Il écrit dans le schéma PostgreSQL `analytics` par upsert (exactement une fois en effet) et publie les
   alertes dans `watchstore.alerts.v1` (au moins une fois). Checkpoints dans MinIO. Un micro-lot part toutes les
   10 s : le chiffre d'affaires de la minute en cours apparaît environ 10 secondes après un paiement, puis il est
   corrigé jusqu'à la clôture de la minute (watermark de 10 minutes).
5. L'**API Dashboard** lit `analytics` et pousse les nouvelles alertes au front en Server-Sent Events.
6. En parallèle, **PySpark** recopie les topics en continu dans la zone raw du lake (Delta sur MinIO) ; des
   jobs nocturnes planifiés par Ofelia alimentent staging, curated et consumption.
7. Tous les logs passent par **Fluent Bit** vers Loki ; les événements de sécurité vont aussi dans Kafka puis
   dans le journal d'audit chaîné du service Logs. Prometheus, Jaeger et Grafana complètent l'observabilité.
8. **Boutique en ligne** : le client navigue sur `storefront` (`:8090`) ; Nginx relaie `/api` vers le service
   **shop**, qui lit le catalogue et le stock, rattache la commande au client par son e-mail (invité ou compte),
   consulte l'état de fraude du client au Dashboard (alertes du job `fraud_detection`) puis lance la Saga
   avec une clé d'idempotence fournie par le navigateur (jamais deux débits).

Mécanismes clés et où les lire :

| Mécanisme                                                                | Où                                                                          | Document                                                          |
| ------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Saga orchestrée et compensation                                          | `services/orders-service/app/services/saga.py`                             | ADR-012, `docs/FLUX.md` §6                                     |
| Idempotence à trois niveaux (Orders, Inventory, Payments)                | `idempotency_keys`, colonnes `idem_key`                                  | `docs/FLUX.md` §6                                              |
| Disjoncteur, retry, bulkhead                                              | `libs/python/.../resilience.py`, `libs/php/.../ResilientClient.php`      | ADR-012                                                           |
| Outbox + CDC                                                              | `data/databases/postgres/sql/0*_*.sql`, `data/kafka/connect/connectors/` | ADR-018                                                           |
| JWT RS256, RBAC, scopes                                                   | `services/auth-service/`, `libs/*/`                                      | ADR-013, `docs/security/rbac_matrix.md`                         |
| Fenêtres, watermarks, écritures idempotentes                            | `data/spark-streaming/`                                                    | ADR-009, ADR-021, `docs/streaming/jobs.md`                      |
| Zones du lake, pseudonymisation HMAC                                      | `data/lakehouse/jobs/`                                                     | ADR-005, `docs/lake/zones.md`                                   |
| Audit chaîné par hachage                                                | `services/logs-service/`                                                   | ADR-020, `docs/logging.md`                                      |
| Boutique : rattachement par e-mail, blocage anti-fraude, limite de débit | `services/shop-service/app/`, `ui/storefront/`                           | [services/shop-service/README.md](services/shop-service/README.md) |

Le détail de chaque étape (fichiers, topics, fenêtres, planning des jobs, limites connues) et le dépannage
sont dans **[docs/FLUX.md](docs/FLUX.md)**.

## 5. Flux de données et interactions

### La Saga en 5 étapes

| Étape               | Qui                    | Quoi                                                                                                         | Si ça échoue                                      |
| -------------------- | ---------------------- | ------------------------------------------------------------------------------------------------------------ | --------------------------------------------------- |
| 1. Prix au Catalogue | Commandes → Catalogue | `productsByIds` (GraphQL) donne le prix de chaque montre ; commande `pending` + outbox `order_created` | 409 `PRODUCT_UNAVAILABLE` : rien n'est créé     |
| 2. Réserve le stock | Commandes → Stock     | `POST /v1/reservations` (tout ou rien)                                                                     | 409 `INSUFFICIENT_STOCK` : commande `cancelled` |
| 3. Encaisse          | Commandes → Paiement  | `POST /v1/payments` (simulé ou Stripe en mode test)                                                       | étape 4                                            |
| 4. Refusé           | Paiement → Commandes  | le paiement est refusé (carte finissant par 0000, montant au-delà de `PAYMENT_LIMIT_CENTS`)              | commande `payment_failed` (402)                   |
| 5. Rends le stock    | Commandes → Stock     | compensation : `release` de la réservation                                                                | le stock redevient disponible                       |

Si le paiement est capturé, Commandes **confirme** la réservation et la commande passe à `paid` (201).

```mermaid
sequenceDiagram
  autonumber
  participant N as Navigateur
  participant T as Traefik
  participant O as Commandes (orders)
  participant C as Catalogue (catalog)
  participant I as Stock (inventory)
  participant P as Paiement (payments)
  participant PG as PostgreSQL (outbox)
  participant K as Kafka
  participant S as Spark Streaming
  participant D as API Dashboard
  N->>T: POST /v1/orders (JWT, Idempotency-Key)
  T->>O: après ForwardAuth (Auth)
  O->>C: GraphQL productsByIds (prix)
  O->>PG: commande pending + outbox order_created
  O->>I: POST /v1/reservations
  O->>P: POST /v1/payments
  alt paiement capturé
    O->>I: confirm ; commande paid (201)
  else refusé
    O->>I: release ; commande payment_failed (402)
  end
  PG-->>K: Debezium (watchstore.orders/inventory/payments.v1)
  K-->>S: micro-lots (KPI, alertes)
  S-->>PG: analytics.kpi_windows, analytics.alerts
  D->>PG: lecture analytics
  D-->>N: SSE event alert
```

Restitution : écran du front (onglets par rôle), Grafana (« Santé », « Indicateurs par rôle »), zone
`consumption` du lake, journal d'audit (`GET /v1/audit`).

## 6. Démarrage et exécution

Prérequis : Docker avec **Compose v2.20 ou plus récent**, `make`, `openssl`.
Windows : WSL 2 ou Git Bash. Mémoire mesurée dans Docker (`docker stats`, après `make demo`) : environ 1,2 Go pour `make up`,
environ 5,7 Go pour `make up-all`. Toutes les JVM ont une
taille fixée : Kafka et Debezium `-Xmx512m`, `spark-streaming` limité à 1,5 Go (1,1 à 1,25 Go mesurés sous trafic), `lake-ingest` 512m, `lake-batch` 1g, MongoDB 0,25 Go de cache. Sous Docker Desktop, 6 à 8 Go pour la VM
suffisent (Settings > Resources > Memory) ; une machine de 12 Go est confortable.

Le premier lancement construit les images (environ 5 min) ; les suivants les réutilisent et démarrent en moins
d'une minute. Après un `git pull` ou une modification du code : `make build` (ou `make restart s=<service>`).

```bash
make init       # crée .env avec des secrets aléatoires + clés JWT (une seule fois)
make up         # socle : bases, outils d'admin, gateway, logs, 8 services, console, boutique, données de démo
make urls       # adresses utiles
make build      # reconstruit les images après un git pull (make up ne reconstruit plus à chaque fois)
```

Puis, couche par couche :

```bash
make up-stream  # + Kafka, Debezium, Spark Structured Streaming : alertes temps réel
make up-obs     # + Prometheus, Grafana, Jaeger
make up-all     # tout, y compris le lake PySpark et son cron
make up-assistant  # + assistante de la boutique (Ollama + pgvector, environ 0,9 Go de plus), à part de up-all
make demo       # trafic simulé par les vraies API (34 vraies montres, 160 clients fictifs réalistes)
```

Connexion à l'application (`http://localhost:8080`) : `admin@watchstore.local`, `analyst@watchstore.local`,
`logistics@watchstore.local` ou `catalog_manager@watchstore.local`, mot de passe = `DEMO_PASSWORD` du `.env`.
Les comptes et le catalogue d'exemple sont créés automatiquement au démarrage (conteneurs `seed-auth`, `seed-catalog`).

| Interface                                                                 | Adresse                         | Profil    |
| ------------------------------------------------------------------------- | ------------------------------- | --------- |
| Application (console + API `/v1`)                                       | http://localhost:8080           | socle     |
| Boutique en ligne (storefront + API `/api`)                             | http://localhost:8090           | socle     |
| Contrats OpenAPI (Swagger)                                                | http://localhost:8083           | socle     |
| pgAdmin                                                                   | http://localhost:5050           | socle     |
| Mongo Express                                                             | http://localhost:8081           | socle     |
| Console MinIO (Silo)                                                      | http://localhost:9001           | socle     |
| Traefik                                                                   | http://localhost:8085           | socle     |
| Grafana (tableaux « Santé » et « Indicateurs par rôle »)            | http://localhost:3000           | obs       |
| Prometheus                                                                | http://localhost:9090           | obs       |
| Jaeger                                                                    | http://localhost:16686          | obs       |
| Spark UI (onglet Structured Streaming)                                    | http://localhost:4040           | stream    |
| Assistante de la boutique (bulle sur toutes les pages, page plein écran) | http://localhost:8090/assistant | assistant |

Tous les ports sont liés à `127.0.0.1` : rien n'est exposé sur le réseau. Ce sont les valeurs par défaut de
`.env.example` : si un port est déjà pris sur votre machine, changez la variable `*_PORT` correspondante dans
`.env` (par exemple `GRAFANA_PORT=3001`), puis relancez ; `make urls` affiche les adresses réelles.

Profils Docker Compose : socle (aucun profil), `stream`, `lake` (exige `stream`), `obs`, `demo` (exige `stream`)
`backup` (conteneur ponctuel de `make backup-check`) et `assistant` (chatbot de la boutique, hors de `make up-all`
pour garder la RAM basse : `make up-assistant`). Fichiers et conteneurs de chaque profil : section 3,
« Fichiers Compose inclus ». Détail par couche : [data/README.md](data/README.md),
[gateway/README.md](gateway/README.md), [observability/README.md](observability/README.md).

Variables les plus utiles (toutes dans `.env.example`) :

| Variable                                          | Rôle                                                                                       | Défaut                                                |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `COMPOSE_PROFILES`                              | profils lancés par un simple `docker compose up`                                         | vide (socle)                                           |
| `BIND_ADDRESS`                                  | adresse des ports publiés                                                                  | `127.0.0.1`                                          |
| `GATEWAY_PORT` et les autres `*_PORT`         | ports publiés                                                                              | voir le tableau ci-dessus                              |
| `DEMO_PASSWORD`                                 | mot de passe des comptes de démonstration                                                  | généré par `make init`                            |
| `SVC_WEB_API_KEY`                               | clé du compte technique `svc-web` (service shop de la boutique, générateur, tests e2e) | généré                                              |
| `STOREFRONT_PORT`                               | port de la boutique en ligne                                                                | `8090`                                               |
| `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY` | clés Stripe de **test** (payments, shop) ; vides = paiement simulé                  | vides                                                  |
| `JWT_ACCESS_TTL_SECONDS`                        | durée du jeton d'accès                                                                    | `900`                                                |
| `PAYMENT_LIMIT_CENTS`                           | montant au-delà duquel Payments refuse                                                     | `500000` (5 000 €)                                  |
| `PG_SERVICE_SCHEMAS`                            | schémas et rôles PostgreSQL créés à l'initialisation                                   | `orders inventory payments auth analytics logs shop` |
| `LOKI_RETENTION`                                | conservation des logs                                                                       | `168h`                                               |
| `TZ`                                            | fuseau (cron, lake)                                                                         | `Europe/Paris`                                       |
| `LOG_LEVEL`                                     | niveau de log des services                                                                  | `INFO`                                               |

Tests :

```bash
make test        # tests unitaires Python (auth, orders, payments, logs) + validation des contrats
make test-e2e    # parcours de bout en bout sur la pile lancée
make hooks       # installe les vérifications pre-commit
```

## 7. Exemples pratiques

### Démonstrations de soutenance

| Commande                                        | Preuve demandée par le sujet                                             |
| ----------------------------------------------- | ------------------------------------------------------------------------- |
| `make demo-rupture`                           | Alerte de rupture qui apparaît en direct dans la Vue d'ensemble          |
| `make demo-refus`                             | Paiement refusé : la Saga rend le stock                                  |
| `make chaos-stock`                            | Circuit breaker ouvert, service « dégradé » dans Grafana              |
| `make chaos-spark` puis `make check-counts` | Arrêt brutal du driver Spark, reprise depuis les checkpoints sans écart |
| `make restore-lake VERSION=n`                 | Retour à une version précédente du lake                                |
| `make quality-report`                         | Rapport de qualité conservé du lake (lignes valides, rejetées, par règle) |
| `make alert-delay`                            | Délai entre une panne et son alerte (statut dégradé, `ServiceDown`), cible < 10 s |
| `make latency-check`                          | Délais de bout en bout : stock vers onglet Logistique (p95 < 5 s), prix vers boutique (< 1 min) |
| `make load-test`                              | Test de charge : latences p50/p95/p99, intégrité de la base sous charge, quotas (429), EXPLAIN ANALYZE |
| `make test-e2e`                               | 401 sans jeton, 403 avec un mauvais rôle, 201 avec le bon                |
| `make backup-check`                           | Sauvegarde PostgreSQL + MongoDB et restauration vérifiée                |

Ces cibles (sauf `make test-e2e` et `make backup-check`) demandent que le profil `stream` tourne (`make up-stream`).

### Appeler l'API

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@watchstore.local","password":"<DEMO_PASSWORD du .env>"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -s http://localhost:8080/v1/orders -o /dev/null -w '%{http_code}\n'                          # 401 (sans jeton)
curl -s http://localhost:8080/v1/dashboard/summary -H "Authorization: Bearer $TOKEN"               # KPI du jour
curl -s -X POST http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"query":"{ brands }"}'                                 # {"data":{"brands":[...]}}
curl -N http://localhost:8080/v1/dashboard/alerts/stream -H "Authorization: Bearer $TOKEN"         # alertes en direct (SSE)
```

API de la boutique (sans jeton : c'est le service shop qui porte le compte technique) :

```bash
curl -s http://localhost:8090/api/config                     # {"stripe_publishable_key":null,"payment_provider":"simulation"}
curl -s "http://localhost:8090/api/products?category=automatique&sort=prix-croissant"
```

### Interroger les données

```bash
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT metric, max(window_start), sum(value) FROM analytics.kpi_windows GROUP BY 1"
docker compose --profile stream exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 --topic watchstore.payments.v1 --from-beginning --max-messages 3
```

### Ajouter un service

```bash
make new-service NAME=search LANG=python ROUTE=/v1/search     # services/search-service : couches, Dockerfile, compose, schéma PostgreSQL
docker compose up -d --build search                             # le conteneur s'appelle « search »
```

Le nouveau service a automatiquement sa route publique protégée par jeton, la collecte de ses métriques
et de ses logs, et sa documentation dans Swagger dès que son contrat est déposé.
Modèles et script : [scripts/templates/README.md](scripts/templates/README.md).

### Quel fichier ouvrir pour...

| Besoin                             | Fichier                                                                                                |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------ |
| comprendre un flux de bout en bout | `docs/FLUX.md`                                                                                       |
| changer une route publique         | `services/<nom>-service/compose.yaml` (labels Traefik) et `contracts/openapi/<contrat>.v1.yaml`    |
| changer une règle de la Saga      | `services/orders-service/app/saga.py`                                                                |
| changer un seuil d'alerte          | variable `ALERT_*` du `.env` (référence : `data/spark-streaming/alert_rules.yaml`)             |
| ajouter un topic Kafka             | `data/kafka/topics/topics.txt`                                                                       |
| changer le planning nocturne       | `data/cron/ofelia.ini`                                                                               |
| ajouter une variable               | `.env.example` (puis la passer dans le compose concerné)                                            |
| changer un droit                   | `docs/security/rbac_matrix.md` puis `require_role(...)` dans le service                            |
| changer une page de la boutique    | `ui/storefront/src/pages/` (API : `services/shop-service/app/`)                                    |
| changer une règle anti-fraude     | `data/spark-streaming/jobs/fraud_detection.py`, `data/dashboard-api/app/services/fraud_service.py` |

## 8. Guide de navigation et de maintenance

### Règles du monorepo

1. Un service n'importe jamais le code d'un autre : il appelle son API ou lit ses événements.
2. Les contrats d'abord : on modifie `contracts/`, puis le code.
3. Une variable nouvelle va dans `.env.example`, jamais en dur dans un compose ; aucun secret dans le dépôt.
4. Mêmes conventions partout : port 8000, `/healthz`, `/metrics`, logs JSON au format `contracts/logs/`.
5. Chaque service a ses données privées (son schéma PostgreSQL et son rôle `svc_<nom>`).

Voir [CONTRIBUTING.md](CONTRIBUTING.md) pour les branches, les commits et la définition de fini.

### Où lire les logs

`make logs s=<service>` (ou `docker compose logs <service>`), Grafana > Explore > Loki (profil `obs`),
onglet Observabilité du front (admin, service Logs), `make ps` pour l'état des conteneurs. Erreurs fréquentes
(port pris, mémoire, KPI à zéro, DNS du build PHP) : `docs/FLUX.md`, section 15.

### Vérifié et à vérifier

Vérifié hors pile : configuration Docker Compose valide (tous profils), lint Python, tests unitaires,
contrats valides, front compilé contre les contrats.

Vérifié sur la pile démarrée (Docker Desktop, VM de 10 Go) : images construites, socle et profils `stream`,
`obs`, `lake` et `demo` lancés ensemble. Fonctionnent de bout en bout : prise de commande par la gateway,
Saga (paiement accepté et refusé, stock rendu), publication outbox par Debezium (CDC) vers Kafka, requêtes Spark Structured Streaming
et alertes affichées à l'écran.

À vérifier : les jobs batch du lake lancés par le cron (planning corrigé le 29/10, premier passage nocturne
à observer : `docker compose logs cron`), les tables curated `fact_order_lines`, `fact_shipments`, `dim_date`,
les tâches PostgreSQL planifiées (partitions, purge outbox), `make backup-check`, les alertes
`LogPipelineStalled` et `BatchJobNotSucceeded` (page `/alerts` de Prometheus ; pas d'Alertmanager).
Boutique : parcours complet (compte, Stripe en mode test, blocage par la détection de fraude) à vérifier sur la pile
démarrée ; contrat `contracts/openapi/shop.v1.yaml` et tests unitaires en place.

### Carte de la documentation

Chaque dossier du dépôt a son README (plan commun en 8 sections). Points d'entrée par dossier :

| Dossier                         | README                                              | Contenu                                                                                                                                                                                                                                                                              |
| ------------------------------- | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Guide d'utilisation             | [docs/GUIDE_UTILISATION.md](docs/GUIDE_UTILISATION.md) | Installer, se connecter, utiliser la console et la boutique, démonstrations, rapport de qualité |
| Grille des compétences          | [docs/GRILLE_COMPETENCES.md](docs/GRILLE_COMPETENCES.md) | Chaque critère du bloc 1 relié à sa preuve et à sa commande |
| Veille technologique            | [docs/VEILLE_TECHNOLOGIQUE.md](docs/VEILLE_TECHNOLOGIQUE.md) | Streaming et traitement : solutions comparées, choix, pistes |
| Test de charge                  | [tests/charge/README.md](tests/charge/README.md) | Latences, intégrité sous charge, quotas, EXPLAIN ANALYZE (`make load-test`) |
| Vue d'ensemble des flux         | [docs/FLUX.md](docs/FLUX.md)                         | Chemin des données de bout en bout, ports, rôles, Saga, topics, jobs, dépannage                                                                                                                                                                                                   |
| `services/`                   | [services/README.md](services/README.md)             | Les microservices métier, structure en couches                                                                                                                                                                                                                                      |
| `services/orders-service/`    | [README](services/orders-service/README.md)          | Commandes, clients, Saga, réconciliation                                                                                                                                                                                                                                            |
| `services/stock-service/`     | [README](services/stock-service/README.md)           | Entrepôts, stock, réservations                                                                                                                                                                                                                                                     |
| `services/payment-service/`   | [README](services/payment-service/README.md)         | Paiement simulé ou Stripe (mode test)                                                                                                                                                                                                                                               |
| `services/catalog-service/`   | [README](services/catalog-service/README.md)         | Catalogue PHP, GraphQL sur MongoDB                                                                                                                                                                                                                                                   |
| `services/auth-service/`      | [README](services/auth-service/README.md)            | Connexion, JWT RS256, comptes, rôles, ForwardAuth                                                                                                                                                                                                                                   |
| `services/logs-service/`      | [README](services/logs-service/README.md)            | Recherche dans Loki, journal d'audit chaîné                                                                                                                                                                                                                                        |
| `services/shop-service/`      | [README](services/shop-service/README.md)            | API de la boutique : catalogue, comptes clients, commande, anti-fraude                                                                                                                                                                                                               |
| `services/assistant-service/` | [README](services/assistant-service/README.md)       | Assistante de la boutique : RAG local (Ollama, pgvector), stock et commandes en direct                                                                                                                                                                                               |
| `data/`                       | [data/README.md](data/README.md)                     | Couche données : [kafka](data/kafka/README.md), [spark](data/spark/README.md), [spark-streaming](data/spark-streaming/README.md), [lakehouse](data/lakehouse/README.md), [dashboard-api](data/dashboard-api/README.md), [databases](data/databases/README.md), [cron](data/cron/README.md) |
| `data/databases/`             | [data/databases/README.md](data/databases/README.md) | [postgres](data/databases/postgres/README.md) · [mongo](data/databases/mongo/README.md) · [minio](data/databases/minio/README.md) · [pgadmin](data/databases/pgadmin/README.md)                                                                                                       |
| `data/kafka/`                 | [data/kafka/README.md](data/kafka/README.md)         | [topics](data/kafka/topics/README.md) · [connect](data/kafka/connect/README.md)                                                                                                                                                                                                       |
| `gateway/`                    | [gateway/README.md](gateway/README.md)               | [traefik](gateway/traefik/README.md) · [swagger](gateway/swagger/README.md)                                                                                                                                                                                                           |
| `observability/`              | [observability/README.md](observability/README.md)   | [fluent-bit](observability/fluent-bit/README.md) · [loki](observability/loki/README.md) · [prometheus](observability/prometheus/README.md) · [grafana](observability/grafana/README.md) · [otel](observability/otel/README.md)                                                        |
| `ui/`                         | [ui/README.md](ui/README.md)                         | [console](ui/console/README.md) (exploitation) · [storefront](ui/storefront/README.md) (boutique en ligne)                                                                                                                                                                            |
| `contracts/`                  | [contracts/README.md](contracts/README.md)           | Contrats : [openapi](contracts/openapi/README.md), [graphql](contracts/graphql/README.md), [events](contracts/events/README.md), [logs](contracts/logs/README.md), [catalog](contracts/catalog/README.md)                                                                                 |
| `ci/`                         | [ci/README.md](ci/README.md)                         | Validation des contrats ; workflows dans [.github/workflows](.github/workflows/README.md)                                                                                                                                                                                             |
| `libs/`                       | [libs/README.md](libs/README.md)                     | Bibliothèques communes ([Python](libs/python/README.md), [PHP](libs/php/README.md))                                                                                                                                                                                                   |
| `docs/`                       | [docs/README.md](docs/README.md)                     | [ADR](docs/adr/README.md), [diagrammes](docs/diagrams/README.md), [lake](docs/lake/README.md), [planning](docs/planning/README.md), [sécurité](docs/security/README.md), [streaming](docs/streaming/README.md), [logs](docs/logging.md)                                                   |
| `tools/`                      | [tools/README.md](tools/README.md)                   | [traffic-generator](tools/traffic-generator/README.md), [chaos](tools/chaos/README.md), [backup](tools/backup/README.md)                                                                                                                                                                |
| `tests/`                      | [tests/README.md](tests/README.md)                   | Tests transverses ([e2e](tests/e2e/README.md))                                                                                                                                                                                                                                        |
| `scripts/`                    | [scripts/README.md](scripts/README.md)               | `init-env.sh`, `new-service.sh`, [templates](scripts/templates/README.md)                                                                                                                                                                                                         |
| `secrets/`                    | [secrets/README.md](secrets/README.md)               | Clés et secrets générés (non versionnés)                                                                                                                                                                                                                                        |
| `.github/`                    | [.github/README.md](.github/README.md)               | [CI](.github/workflows/README.md), CODEOWNERS, [modèles d&#39;issue](.github/ISSUE_TEMPLATE/README.md)                                                                                                                                                                                |
| Contribution                    | [CONTRIBUTING.md](CONTRIBUTING.md)                   | Branches, commits, définition de fini                                                                                                                                                                                                                                               |

Par où commencer selon le besoin : démarrer la pile → section 6 ; comprendre une commande → `docs/FLUX.md` ;
modifier une API → `contracts/README.md` puis le README du service ; ajouter une alerte →
`data/spark-streaming/README.md` ; modifier la boutique → `ui/storefront/README.md` puis
`services/shop-service/README.md` ; ajouter une table au lake → `data/lakehouse/README.md` ; comprendre une
décision → `docs/adr/README.md`.

---

Liens : [contracts/](contracts/README.md) · [services/](services/README.md) · [data/](data/README.md) · [gateway/](gateway/README.md) ·
[observability/](observability/README.md) · [ui/](ui/README.md) · [ci/](ci/README.md) · [docs/](docs/README.md) · [libs/](libs/README.md) ·
[tools/](tools/README.md) · [tests/](tests/README.md) · [scripts/](scripts/README.md) · [secrets/](secrets/README.md) · [.github/](.github/README.md)
