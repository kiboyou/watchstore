# Flux complet de WatchStore

Ce document suit le chemin des données de bout en bout : une requête du navigateur, la création d'une
commande (Saga), la publication des événements (outbox + Debezium), leur transport (Kafka), leur traitement
temps réel (Spark Structured Streaming), leur affichage (Dashboard, front), leur archivage (lake), et enfin les logs,
l'audit et l'observabilité.

Chaque affirmation renvoie au fichier qui la porte. Quand une partie n'est pas implémentée ou n'est qu'un
squelette, c'est dit explicitement (repère **Non implémenté**). Le document décrit le code au moment de sa
rédaction : si le code change, le code fait foi.

## Sommaire

1. [Vue d'ensemble](#1-vue-densemble)
2. [Démarrer : profils Docker Compose et commandes make](#2-démarrer--profils-docker-compose-et-commandes-make)
3. [Points d'entrée (ports)](#3-points-dentrée-ports)
4. [Chemin d'une requête](#4-chemin-dune-requête)
5. [Authentification et rôles](#5-authentification-et-rôles)
6. [Saga de création de commande](#6-saga-de-création-de-commande)
7. [Outbox et CDC (Debezium)](#7-outbox-et-cdc-debezium)
8. [Kafka : les topics](#8-kafka--les-topics)
9. [Spark Structured Streaming : le temps réel](#9-spark-structured-streaming--le-temps-réel)
10. [Service Dashboard](#10-service-dashboard)
11. [Front SolidJS](#11-front-solidjs)
12. [Data lake](#12-data-lake)
13. [Logs et audit](#13-logs-et-audit)
14. [Observabilité](#14-observabilité)
15. [Dépannage](#15-dépannage)
16. [Pour aller plus loin](#16-pour-aller-plus-loin)

---

## 1. Vue d'ensemble

### Schéma de bout en bout

```mermaid
flowchart LR
  U["Navigateur"] --> T["Traefik :8080<br/>routage, rate limit, ForwardAuth"]
  CL["Client de la boutique"] --> SF["storefront :8090<br/>(Nginx, /api)"] --> SHOP["Shop (API boutique)"]
  SHOP -->|"compte svc-web : commandes"| ORD
  SHOP -->|"blocage fraude ?"| DASH
  GEN["Générateur de trafic<br/>tools/traffic-generator"] -->|"commandes (compte svc-web)"| T
  T -.->|"vérifie le JWT"| AUTH["Auth"]
  T --> FE["Front SolidJS (Nginx)"]
  T --> ORD["Orders (Saga)"]
  T --> INV["Inventory"]
  T --> PAY["Payments"]
  T --> CAT["Catalog (PHP, GraphQL)"]
  T --> DASH["Dashboard"]
  T --> LOGS["Logs"]
  ORD -->|"prix (GraphQL)"| CAT
  ORD -->|"réserver, confirmer, libérer"| INV
  ORD -->|"payer"| PAY
  CAT --> MONGO[("MongoDB<br/>catalog.products")]
  ORD --> PG[("PostgreSQL<br/>un schéma par service<br/>+ tables outbox")]
  INV --> PG
  PAY --> PG
  AUTH --> PG
  PG -->|"WAL logique"| DBZ["Debezium<br/>(Kafka Connect)"]
  MONGO -->|"change stream"| DBZ
  DBZ --> K[["Kafka<br/>watchstore.*.v1"]]
  GEN -->|"clickstream"| K
  K --> FL["Spark Structured Streaming<br/>7 jobs, 12 requêtes<br/>(dont fraude par client)"]
  FL -->|"KPI, alertes, fraude, remplissage"| AN[("PostgreSQL<br/>schéma analytics")]
  FL -->|"alerts.v1 et *.dlq"| K
  AN --> DASH
  K --> ING["lake-ingest (PySpark)"]
  ING --> RAW[("MinIO, Delta<br/>zone raw")]
  RAW --> BATCH["Jobs batch PySpark<br/>planifiés par Ofelia"]
  BATCH --> ZONES[("staging, curated,<br/>consumption")]
  ALL["Tous les conteneurs"] -->|"pilote de logs fluentd"| FB["Fluent Bit"]
  FB --> LOKI[("Loki")]
  FB -->|"logs category=audit"| K
  K -->|"watchstore.audit.v1"| LOGS
  LOGS --> AUD[("PostgreSQL<br/>schéma audit")]
  LOGS --> LOKI
```

Images complémentaires (Graphviz) : `docs/diagrams/architecture.png`, `saga.png`, `lake.png`,
`logging.png`, `pg_schema.png`.

### Les composants et leur place dans le dépôt

| Composant | Rôle dans le flux | Code | Conteneur(s) |
|---|---|---|---|
| Traefik | Porte d'entrée unique, routage par préfixe, rate limit, vérification du jeton | `gateway/traefik/`, labels dans `services/*/compose.yaml` | `traefik` |
| Auth (Python) | Connexion, émission des JWT RS256, comptes techniques, `/verify` pour Traefik | `services/auth-service/` | `auth`, `seed-auth` |
| Orders (Python) | Commandes, clients, orchestration de la Saga | `services/orders-service/` | `orders` |
| Inventory (Python) | Entrepôts, stock, réservations | `services/stock-service/` | `inventory` |
| Payments (Python) | Paiement simulé ou Stripe en mode test | `services/payment-service/` | `payments` |
| Catalog (PHP / Symfony) | Catalogue de montres en GraphQL sur MongoDB | `services/catalog-service/` | `catalog`, `seed-catalog` |
| Dashboard (Python) | Lecture des résultats de Spark Structured Streaming (schéma `analytics`), SSE des alertes, état de fraude d'un client, santé | `data/dashboard-api/` | `dashboard` |
| Logs (Python) | Recherche dans Loki, journal d'audit chaîné | `services/logs-service/` | `logs` |
| Front (TypeScript / SolidJS) | Console interne à onglets par rôle | `ui/console/` | `frontend` |
| Shop (Python) | API de la boutique en ligne : catalogue, commande par la Saga d'Orders (compte `svc-web`), contrôle de fraude au Dashboard avant paiement | `services/shop-service/` | `shop` |
| Storefront (TypeScript / SolidJS) | Boutique en ligne des clients (port `STOREFRONT_PORT`, `/api` relayé vers `shop`, sans Traefik) ; paiement simulé ou Stripe en mode test | `ui/storefront/` | `storefront` |
| Bibliothèques communes | JWT, rôles, logs JSON, client HTTP résilient, enveloppe d'événement | `libs/python/watchstore_common/`, `libs/php/watchstore-common/` | (incluses dans les images) |
| Contrats | OpenAPI, GraphQL, enveloppe d'événement, format de log | `contracts/` | `swagger-ui` les affiche |
| Bases et stockage | PostgreSQL, MongoDB (replica set `rs0`), Redis, MinIO (fork « Silo ») | `data/databases/postgres/`, `data/databases/mongo/`, `data/databases/minio/`, `data/databases/compose.yaml` | `postgres`, `mongo`, `redis`, `minio`, `minio-init` |
| Kafka + Debezium | Transport des événements, CDC | `data/kafka/topics/`, `data/kafka/connect/`, `data/kafka/compose.yaml` | `kafka`, `kafka-init`, `kafka-connect`, `connect-init` |
| Spark Structured Streaming (PySpark) | Calculs temps réel | `data/spark-streaming/`, image `data/spark/` | `spark-streaming` |
| Lake (PySpark + Delta) | Archivage et modèle analytique | `data/lakehouse/`, `data/spark/`, `data/cron/` | `lake-ingest`, `lake-batch`, `cron` |
| Logs | Collecte et stockage | `observability/fluent-bit/`, `observability/loki/` | `fluent-bit`, `loki` |
| Observabilité | Métriques, traces, tableaux de bord | `observability/prometheus/`, `observability/otel/`, `observability/grafana/` | `prometheus`, `pushgateway`, `kafka-exporter`, `otel-collector`, `jaeger`, `grafana` |
| Outils | Générateur de trafic, pannes volontaires, sauvegarde | `tools/` | `traffic-generator` |

`docker-compose.yml` à la racine ne déclare aucun service : il inclut le `compose.yaml` de chaque dossier
(`data/databases/`, `data/kafka/`, `data/spark-streaming/`, `data/lakehouse/`, `gateway/`, `observability/`, `tools/`,
chaque service et chaque front). Toutes les variables viennent de `.env` (créé par `make init`
depuis `.env.example`).

---

## 2. Démarrer : profils Docker Compose et commandes make

### Profils

Les services sans profil forment le **socle** ; les autres ne démarrent que si leur profil est activé.
Liste obtenue avec `docker compose --profile <p> config --services`.

| Profil | Services démarrés | Remarque |
|---|---|---|
| socle (aucun) | `postgres`, `mongo`, `redis`, `minio`, `minio-init`, `pgadmin`, `mongo-express`, `traefik`, `swagger-ui`, `fluent-bit`, `loki`, les 8 services (`auth`, `orders`, `inventory`, `payments`, `catalog`, `dashboard`, `logs`, `shop`), `frontend`, `storefront`, `seed-auth`, `seed-catalog` | 23 services. Sans Kafka : pas d'événements, pas d'alertes, pas de KPI, pas de journal d'audit. |
| `stream` | `kafka`, `kafka-init`, `kafka-connect`, `connect-init`, `spark-streaming` | `kafka-init` et `connect-init` font leur travail puis s'arrêtent. |
| `obs` | `prometheus`, `pushgateway`, `kafka-exporter`, `grafana`, `otel-collector`, `jaeger` | `kafka-exporter` a besoin de Kafka (profil `stream`). |
| `lake` | `lake-ingest`, `lake-batch`, `cron` | **Exige `stream`** : `lake-ingest` dépend de `kafka-init`. |
| `demo` | `traffic-generator` | **Exige `stream`** : le générateur dépend de `kafka`. |
| `backup` | `backup` | Conteneur ponctuel de `make backup-check`. |

Au total, 38 services avec les profils `stream`, `lake`, `obs` et `demo` (39 avec `backup`).

### Commandes make (lues dans le `Makefile`)

| Commande | Ce qu'elle fait |
|---|---|
| `make init` | Crée `.env` depuis `.env.example` (chaque `CHANGE_ME` devient un secret aléatoire), génère les clés JWT et `secrets/connect.properties`. Ne fait rien si `.env` existe déjà. |
| `make config` | Valide toute la configuration (tous profils) sans rien démarrer. |
| `make up` | Socle, puis affiche les adresses (`make urls`). |
| `make up-stream` | Socle + `stream`. |
| `make up-obs` | Socle + `obs`. |
| `make up-all` | Socle + `stream` + `lake` + `obs` (pas `demo`). |
| `make stop` / `make down` / `make reset` | Met en pause sans supprimer les conteneurs / supprime les conteneurs (données gardées) / supprime aussi et **efface les volumes** (les scripts d'initialisation des bases sont rejoués au démarrage suivant). |
| `make ps`, `make logs s=orders`, `make build s=orders`, `make restart s=orders`, `make shell s=orders` | État, logs, reconstruction, relance après modification, terminal. |
| `make seed` | Rejoue `seed-auth` et `seed-catalog` (idempotents). |
| `make demo`, `make demo-rupture`, `make demo-refus` | Générateur de trafic (`--rate 2`, `--rate 3 --burst WS-000001`, `--rate 1 --declined`), avec les profils `stream` et `demo`. |
| `make chaos-stock` | Arrête `inventory` 60 s (`tools/chaos/stop_service.sh`) : le disjoncteur de Orders s'ouvre. |
| `make chaos-spark` | `kill -9` du driver Spark Structured Streaming ; Docker le relance et chaque requête reprend depuis son checkpoint (`tools/chaos/kill_spark_streaming.sh`). |
| `make check-counts` | Compare les `payment_captured` de Kafka et la somme `orders_count` calculée par Spark Structured Streaming (`tools/traffic-generator/compare_counts.py`). Écart attendu : 0. |
| `make lake-job j="..."` | Lance un job du lake dans `lake-batch` (voir [section 12](#12-data-lake)). |
| `make restore-lake VERSION=n` | Historique puis `RESTORE` de `curated/fact_stock_snapshots` à la version `n`. |
| `make test`, `make test-e2e` | Tests unitaires Python et contrats ; parcours de bout en bout sur la pile lancée. |
| `make new-service ...`, `make db-add-schema NAME=...` | Ajout d'un service. |

Les cibles `demo`, `demo-rupture`, `demo-refus` et `check-counts` activent les profils `stream` **et** `demo`
(le générateur dépend de `kafka`). Pour laisser le générateur tourner en arrière-plan avec sa commande par défaut
(`python generate.py`, 1 session par seconde) : `docker compose --profile stream --profile demo up -d traffic-generator`.

### Données de démonstration (catalogue, clients, trafic)

- **Catalogue** (`data/databases/mongo/seed/02_exemples_produits.json`, importé par `seed-catalog`) : **34 vraies montres**
  de marques connues (Seiko, Tissot, Hamilton, Longines, Oris, Tudor, Omega, Mido, Casio, Citizen, Swatch, Apple,
  Garmin, Samsung, Withings, Google, Polar…) et 4 bracelets, avec leurs caractéristiques publiques (calibre,
  réserve de marche, étanchéité, diamètre, capteurs). Les prix sont des **prix publics indicatifs**, pas un tarif officiel.
- **Stock initial** (`data/databases/postgres/sql/07_seed_reference.sql`) : Reims ≈ 73 %, Paris ≈ 55 %, Lyon ≈ 28 % de leur
  capacité (sous le seuil d'alerte de 90 %) ; le coffre de Lyon ne garde que les pièces à plus de 1 500 €.
- **Clients** (`tools/traffic-generator/customers.py`) : 160 personnes **fictives** aux noms français courants,
  toujours les mêmes (graine fixe). E-mails sur les domaines réservés `example.com/.org/.net`, téléphones dans la plage
  réservée à la fiction par l'ARCEP (06 39 98 xx xx) : aucune donnée ne peut viser une vraie personne. Le générateur
  crée les clients absents par `POST /v1/customers` et retrouve les autres en lecture seule (`ANALYTICS_DSN`).
- **Trafic** (`tools/traffic-generator/generate.py`) : chaque session regarde 1 à 4 montres (les moins chères plus
  souvent), en met une au panier, et commande 55 % du temps (sinon panier abandonné, détecté par Spark Structured Streaming). Une commande sur
  cinq ajoute un bracelet ; paiement carte (78 %), PayPal (17 %) ou virement (5 %) ; 40 % des achats viennent
  d'habitués. Payments refuse tout montant au-delà de 5 000 € : l'Omega à 6 400 € produit donc des refus « naturels ».

`make lake-job` et `make restore-lake` (`--profile lake exec`) fonctionnent, eux, quand la pile tourne.

---

## 3. Points d'entrée (ports)

Valeurs par défaut de `.env.example`. Tous les ports sont publiés sur `BIND_ADDRESS=127.0.0.1` :
rien n'est exposé au réseau.

| Interface | Adresse par défaut | Variable | Profil |
|---|---|---|---|
| Application : front + API `/v1/...` | http://localhost:8080 | `GATEWAY_PORT` | socle |
| Boutique en ligne (storefront + API `/api` du service shop) | http://localhost:8090 | `STOREFRONT_PORT` | socle |
| Tableau de bord Traefik | http://localhost:8085 | `TRAEFIK_DASHBOARD_PORT` | socle |
| Swagger UI (contrats OpenAPI) | http://localhost:8083 | `SWAGGER_PORT` | socle |
| pgAdmin | http://localhost:5050 | `PGADMIN_PORT` | socle |
| Mongo Express | http://localhost:8081 | `MONGO_EXPRESS_PORT` | socle |
| Console MinIO / API S3 | http://localhost:9001 / :9000 | `MINIO_CONSOLE_PORT` / `MINIO_API_PORT` | socle |
| PostgreSQL | localhost:5432 | `POSTGRES_PORT` | socle |
| MongoDB | localhost:27017 | `MONGO_PORT` | socle |
| Fluent Bit (entrée « forward ») | localhost:24224 | `FLUENT_BIT_PORT` | socle |
| Interface Spark (onglet Structured Streaming) | http://localhost:4040 | `SPARK_UI_PORT` | stream |
| Kafka (accès depuis la machine) | localhost:29092 | `KAFKA_EXTERNAL_PORT` | stream |
| Grafana | http://localhost:3000 | `GRAFANA_PORT` | obs |
| Prometheus | http://localhost:9090 | `PROMETHEUS_PORT` | obs |
| Jaeger | http://localhost:16686 | `JAEGER_PORT` | obs |

Le port 24224 de Fluent Bit est publié parce que c'est le **démon Docker** (sur la machine) qui envoie les
logs des conteneurs à `localhost:24224` (pilote `fluentd`).

> **Si un port est déjà pris** (autre projet, service local), changez la variable `*_PORT` correspondante
> dans `.env`, puis relancez la commande `make up...`. `make urls` affiche les adresses avec les valeurs du
> `.env`. Exemple réel : sur une machine où un autre projet occupait 3000 et 27017, le `.env` contient
> `GRAFANA_PORT=3001` et `MONGO_PORT=27018`.

Comptes de démonstration (créés par `seed-auth`) : `admin@watchstore.local`, `catalog_manager@watchstore.local`,
`analyst@watchstore.local`, `logistics@watchstore.local`, mot de passe = `DEMO_PASSWORD` du `.env`.

---

## 4. Chemin d'une requête

```
navigateur ──► Traefik :8080 ──► middlewares (rate limit, puis ForwardAuth vers Auth) ──► service :8000
```

### Routage

Traefik (`gateway/traefik/traefik.yml`) découvre les conteneurs par le socket Docker ; seuls ceux qui portent
`traefik.enable=true` sont exposés. Chaque service déclare ses routes par **labels** dans son
`compose.yaml` :

| Préfixe de chemin | Service | Middlewares |
|---|---|---|
| `/v1/auth` | auth | `rate-limit` seulement (pas de jeton pour se connecter) |
| `/v1/admin` | auth | `api-chain` |
| `/v1/orders`, `/v1/order-lines`, `/v1/customers` | orders | `api-chain` |
| `/v1/inventory`, `/v1/warehouses`, `/v1/reservations` | inventory | `api-chain` |
| `/v1/payments` | payments | `api-chain` |
| `/v1/catalog` | catalog | `api-chain` |
| `/v1/dashboard`, `/v1/logistics`, `/v1/platform` | dashboard | `api-chain` |
| `/v1/logs`, `/v1/audit` | logs | `api-chain` |
| `/` (priorité 1, la plus basse) | frontend | aucun |

Le front et l'API partagent donc la même origine (`localhost:8080`) : pas de CORS.

### Middlewares (`gateway/traefik/dynamic.yml`)

- `rate-limit` : `average: 50`, `burst: 100` (par adresse IP source, comportement par défaut de Traefik).
- `jwt-auth` : **ForwardAuth** vers `http://auth:8000/v1/auth/verify`. Traefik transmet l'en-tête
  `Authorization` ; Auth répond 200 avec `X-User-Sub` et `X-User-Roles` (recopiés vers le service), ou 401.
- `api-chain` : `rate-limit` puis `jwt-auth`.

### Dans le service

Le service **revérifie** le jeton avec la clé publique (défense en profondeur, sans appel réseau), puis
contrôle le rôle : 401 si le jeton est absent ou invalide, 403 si le rôle (ou le scope) manque. Les erreurs
ont toutes le format `{code, message, trace_id}` (`libs/python/.../errors.py`).

### Appels entre services

Les appels internes **ne passent pas par Traefik** : ils vont directement à `http://<service>:8000` sur le
réseau Docker (`*_URL` dans `.env.example`). Ils portent le jeton d'un **compte technique** obtenu auprès
d'Auth (`POST /v1/auth/token` avec `client_id` + `api_key`) et mis en cache jusqu'à une minute avant
expiration (`libs/python/.../service_token.py` côté Python, `services/catalog-service/src/Infra/ServiceToken.php`
côté PHP, cache dans Redis).

| Appelant | Compte | Appelle | Pourquoi |
|---|---|---|---|
| orders | `svc-orders` | catalog (GraphQL `productsByIds`), inventory (réservations), payments | Saga |
| catalog | `svc-catalog` | inventory (`GET`/`PUT /v1/inventory/{id}`), orders (`GET /v1/order-lines/exists`) | stock affiché, stock initial à la création, refus de suppression d'un produit déjà commandé |
| générateur de trafic | `svc-web` | `POST /v1/customers`, `POST /v1/orders` **via Traefik** | simuler le site marchand |

---

## 5. Authentification et rôles

### Obtenir un jeton (`services/auth-service/app/main.py`)

| Route | Effet |
|---|---|
| `POST /v1/auth/login` `{email, password}` | Vérifie le mot de passe (bcrypt, coût 12). Limité à 5 tentatives par minute et par couple email + IP (compteur Redis) : au-delà, 429. Renvoie `access_token`, `expires_in`, `refresh_token`. |
| `POST /v1/auth/refresh` `{refresh_token}` | Usage unique : le refresh token est révoqué en étant consommé, un nouveau est émis. Stocké en base sous forme d'empreinte SHA-256, valable 24 h. |
| `POST /v1/auth/token` `{client_id, api_key}` | Jeton d'un compte technique (rôle `service_account` + scopes). |
| `GET /v1/auth/verify` | Utilisée par Traefik (ForwardAuth). |
| `GET /v1/auth/me` | Identité et rôles du jeton. |
| `POST /v1/admin/users`, `POST /v1/admin/roles` | Gestion des utilisateurs (rôle `admin`). |

### Le jeton

JWT signé en **RS256** (`services/auth-service/app/tokens.py`) avec la clé privée `secrets/jwt_private.pem`, que
**seul Auth** monte. Durée : `JWT_ACCESS_TTL_SECONDS=900` (15 min). Contenu : `iss=watchstore-auth`,
`aud=["watchstore"]`, `sub`, `roles`, `scopes`, `iat`, `exp`, `jti`, en-tête `kid=watchstore-key-1`.
Aucune donnée sensible.

Vérification avec la clé publique `secrets/jwt_public.pem` (montée dans tous les services) :

- Python : `libs/python/watchstore_common/src/watchstore_common/security.py` (`JwtVerifier`, `require_role`).
  Vérifie signature, expiration, `iss`, `aud`, présence de `exp`, `sub`, `roles`.
- PHP : `libs/php/watchstore-common/src/JwtVerifier.php` (même règle). Dans le catalogue, la directive
  `@auth(roles: [...])` du contrat GraphQL est appliquée à **chaque champ** par
  `services/catalog-service/src/GraphQL/SchemaFactory.php` ; un refus donne une erreur GraphQL `FORBIDDEN`.

Chaque refus 401/403 est journalisé avec `category="audit"` (message `access_denied`) et finit dans le
journal d'audit (voir [section 13](#13-logs-et-audit)).

### Rôles

Cinq rôles : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`. La matrice de référence
est `docs/security/rbac_matrix.md`. Ce qui est **réellement appliqué** par le code (`require_role(...)`) :

| Route | Rôles autorisés (scope exigé pour un compte technique) |
|---|---|
| `POST /v1/orders`, `POST /v1/customers` | admin, service_account (`orders:create`) |
| `GET /v1/orders`, `GET /v1/orders/{id}` | admin, analyst, logistics, service_account |
| `GET /v1/order-lines/exists` | admin, service_account (`orders:exists`) |
| `POST /v1/reservations`, `.../release`, `.../confirm` | admin, service_account (`inventory:reserve`) |
| `GET /v1/warehouses` | admin, analyst, logistics |
| `GET /v1/inventory/low-stock` | admin, catalog_manager, analyst, logistics |
| `GET /v1/inventory/{product_id}` | les cinq rôles |
| `PUT /v1/inventory/{product_id}` | admin, logistics, service_account (`inventory:init`) |
| `POST /v1/payments` | admin, service_account (`payments:charge`) |
| `GET /v1/dashboard/*` | admin, catalog_manager, analyst, logistics |
| `GET /v1/fraud/customers/{customer_id}` | admin, ou compte technique avec le scope `fraud:read` (`svc-web`, la boutique) | `alerts` (`fraud_*`, `subject_id` = client) | Alertes de fraude récentes du client et `blocked` (alerte critique de moins de `FRAUD_BLOCK_MINUTES`, 30 min) ; lu par `shop` avant chaque paiement |
| `GET /v1/logistics/warehouses/fill-rate` | admin, analyst, logistics |
| `GET /v1/platform/health`, `GET /v1/platform/pipeline` | admin |
| `/v1/admin/*` (comptes, rôles, comptes techniques, accès refusés) | admin |
| `/v1/logs/*`, `/v1/audit`, `/v1/audit/verify` | admin |
| GraphQL `products`, `product` | les cinq rôles |
| GraphQL `productsByIds` | admin, service_account |
| GraphQL mutations (`createProduct`, `updateProduct`, `archiveProduct`, `restoreProduct`, `deleteProduct`) | admin, catalog_manager |

Le scope n'est contrôlé que pour un compte technique ; un `admin` n'en a pas besoin. Scopes attribués par
`services/auth-service/app/seed.py` : `svc-orders` {`catalog:read`, `inventory:reserve`, `payments:charge`},
`svc-catalog` {`inventory:init`, `orders:exists`}, `svc-web` {`orders:create`}.

Ajoutés le 29/10 (ils étaient décrits mais absents du code) :

- `PATCH /v1/orders/{id}/status` (admin, logistics) : transitions manuelles paid → preparing → shipped → delivered,
  annulation depuis paid ou preparing (motif obligatoire, `refund_required` dans l'événement). Une transition
  invalide renvoie **409** `INVALID_STATUS_TRANSITION`. Le passage à `shipped` émet aussi `shipment_created`
  vers `watchstore.shipments.v1`.
- `GET /v1/payments/{payment_id}` et `GET /v1/payments?order_id=` (admin, service_account avec `payments:charge`).
- GraphQL `brands` et la mutation `launchBlackFriday` (pourcentage, période, catégorie et/ou liste de produits ;
  au moins un critère exigé).

### Administration des comptes (`services/auth-service/app/main.py`, écran « Comptes & accès »)

| Route | Effet |
|---|---|
| `GET /v1/admin/users` | Tous les comptes : rôles, actif ou non, création, dernière connexion |
| `POST /v1/admin/users` | Créer un compte (mot de passe de 12 caractères minimum, rôles) |
| `PATCH /v1/admin/users/{id}` | Activer / désactiver (désactiver révoque les sessions) ou renommer |
| `DELETE /v1/admin/users/{id}` | Suppression définitive ; rôles et sessions en cascade, « attribué par » effacé chez les autres |
| `POST /v1/admin/users/{id}/password` | Nouveau mot de passe ; les sessions en cours sont révoquées |
| `POST /v1/admin/roles` | Donner ou retirer un rôle |
| `GET /v1/admin/roles` | Rôles, description, nombre de comptes actifs |
| `GET /v1/admin/clients` | Comptes techniques et leurs scopes (la clé n'est jamais renvoyée) |
| `GET /v1/admin/denials` | Derniers accès refusés (401/403) |
| `GET /v1/auth/me` | Profil du compte connecté (nom, e-mail, rôles, dates) : menu de compte de l'en-tête |

Garde-fou **SELF_LOCKOUT** (409) : un admin ne peut ni retirer son propre rôle admin, ni désactiver, ni supprimer
son propre compte. Chaque action est journalisée avec `category="audit"` (journal d'audit chaîné du service Logs).

---

## 6. Saga de création de commande

La Saga est **orchestrée** par Orders (`services/orders-service/app/saga.py`), qui appelle les autres services
l'un après l'autre et compense en cas d'échec. Elle sert la console, le générateur de trafic et la **boutique** :
le service `shop` (appelé par le `storefront`) lit d'abord l'état de fraude du client au Dashboard
(`GET /v1/fraud/customers/{id}`, 403 si le client est bloqué), puis crée la commande par `POST /v1/orders` avec le
compte technique `svc-web` ; `customer_id` et l'empreinte de carte sont transmis jusqu'au paiement, pour
`FraudDetectionJob`. Chaque écriture métier écrit son événement dans la table
`outbox` **dans la même transaction** (`services/orders-service/app/repository.py`, `libs/python/.../events.py`).

```mermaid
sequenceDiagram
  autonumber
  participant C as Client (front ou svc-web)
  participant T as Traefik
  participant A as Auth
  participant O as Orders
  participant CAT as Catalog
  participant I as Inventory
  participant P as Payments
  participant DB as PostgreSQL
  C->>T: POST /v1/orders + Idempotency-Key
  T->>A: GET /v1/auth/verify (ForwardAuth)
  A-->>T: 200 + X-User-Sub, X-User-Roles
  T->>O: POST /v1/orders
  O->>DB: clé déjà vue dans idempotency_keys ?
  alt clé connue, même corps
    O-->>C: code et corps d'origine + Idempotent-Replayed: true
  else clé connue, corps différent
    O-->>C: 422 IDEMPOTENCY_KEY_REUSED
  end
  O->>CAT: GraphQL productsByIds (prix, statut)
  O->>DB: transaction : commande pending + lignes + outbox order_created
  O->>I: POST /v1/reservations (Idempotency-Key resa-ID)
  alt stock insuffisant
    I-->>O: 409
    O->>DB: transaction : cancelled + outbox order_cancelled
    O-->>C: 409 INSUFFICIENT_STOCK
  end
  I-->>O: 201 reservation_id (outbox stock_reserved)
  O->>P: POST /v1/payments (Idempotency-Key pay-ID)
  alt paiement refusé
    P-->>O: 402 + refusal_reason (outbox payment_refused)
    O->>I: POST /v1/reservations/ID/release (outbox stock_released)
    O->>DB: transaction : payment_failed + outbox order_payment_failed
    O-->>C: 402 + commande
  else paiement capturé
    P-->>O: 201 + payment_id (outbox payment_captured)
    O->>I: POST /v1/reservations/ID/confirm (outbox stock_shipped)
    O->>DB: transaction : paid + outbox order_paid
    O-->>C: 201 + commande
  end
```

### Pas à pas

| Étape | Ce qui se passe | En cas d'échec |
|---|---|---|
| 0. Entrée | `POST /v1/orders` exige l'en-tête `Idempotency-Key` (8 à 64 caractères) et un corps `{customer_id, lines: [{product_id, quantity}], payment: {method, card_last4}}`. | 422 si l'en-tête manque. |
| 1. Idempotence | Empreinte SHA-256 du corps. Si la clé existe dans `orders.idempotency_keys` : même corps, renvoi du **code et du corps d'origine** (201, 202, 402, 409, 502, 503) avec l'en-tête `Idempotent-Replayed: true` ; corps différent, **422** `IDEMPOTENCY_KEY_REUSED` ; requête d'origine encore en cours, **409** `IDEMPOTENCY_IN_PROGRESS` (`Retry-After: 2`). Aucune nouvelle réservation. | |
| 2. Prix | Appel GraphQL `productsByIds` au catalogue (prix courant, promotion incluse). Chaque produit doit exister et être `ACTIVE`. | **409** `PRODUCT_UNAVAILABLE`, aucune commande créée. |
| 3. Commande `pending` | Une transaction : `orders`, `order_lines` (nom et prix copiés au moment de l'achat), `order_status_history`, `idempotency_keys`, outbox `order_created`. | |
| 4. Réservation | `POST /v1/reservations` avec `Idempotency-Key: resa-<order_id>`. Inventory réserve **tout ou rien** dans une transaction : pour chaque ligne, l'entrepôt qui a le plus de disponible (une ligne n'est pas répartie sur plusieurs entrepôts), fonction SQL `reserve_line()` qui refuse si `on_hand - reserved < quantité`, outbox `stock_reserved` par ligne. | 409 : commande `cancelled` (`insufficient_stock`), outbox `order_cancelled`, réponse **409** `INSUFFICIENT_STOCK`. Inventory injoignable : `cancelled` (`inventory_unavailable`), **503**. |
| 5. Paiement | `POST /v1/payments` avec `Idempotency-Key: pay-<order_id>`. Règle (`services/payment-service/app/main.py`) : carte finissant par `0000`, refus `CARD_DECLINED_TEST` ; montant au-dessus de `PAYMENT_LIMIT_CENTS` (500 000 centimes = 5 000 € par défaut), refus `AMOUNT_OVER_LIMIT` ; sinon `captured`. Outbox `payment_captured` ou `payment_refused`. | |
| 6a. Payé | `POST /v1/reservations/{id}/confirm` : `reserved` et `on_hand` diminuent, mouvement `shipment`, outbox `stock_shipped`. Commande `paid`, outbox `order_paid`, **201**. | |
| 6b. Refusé (compensation) | `POST /v1/reservations/{id}/release` : `reserved` diminue, mouvement `release`, outbox `stock_released`. Commande `payment_failed`, outbox `order_payment_failed`, **402** avec la commande. | Payments injoignable : même compensation, raison `payment_unavailable`, **503**. Si la libération échoue, log `compensation_deferred`. |

`release` et `confirm` sont idempotents : une réservation qui n'est plus `active` est renvoyée telle quelle.
Le code de réponse final est enregistré dans `idempotency_keys.response_code`.

### Idempotence : trois niveaux

1. Orders : `idempotency_keys` (clé fournie par le client).
2. Inventory : colonne `reservations.idem_key` UNIQUE (`resa-<order_id>`).
3. Payments : colonne `payments.idem_key` UNIQUE (`pay-<order_id>`) ; un rejeu renvoie le même paiement
   (200, ou 402 s'il avait été refusé).

C'est ce qui permet au client HTTP de **réessayer** la réservation et le paiement sans risque.

### Disjoncteurs et résilience

**Python** (`libs/python/watchstore_common/src/watchstore_common/resilience.py`), un client par service
appelé (catalog, inventory, payments), réglages dans `services/orders-service/app/config.py` :

| Mécanisme | Valeur |
|---|---|
| Timeout | connexion 0,5 s, lecture 2 s |
| Retry | 2 nouvelles tentatives (3 au total), seulement si l'appel est déclaré idempotent ; attente exponentielle avec gigue (0,1 s, 0,2 s...) ; uniquement sur erreur réseau ou 5xx |
| Disjoncteur | s'ouvre après 5 échecs consécutifs ; ouvert, il répond tout de suite **503** `DEPENDENCY_UNAVAILABLE` avec `Retry-After: 15` ; après 15 s, la requête suivante le fait passer en demi-ouvert. En demi-ouvert, le nombre de requêtes d'essai **n'est pas limité** : toutes celles qui arrivent passent (dans la limite du bulkhead) jusqu'au premier résultat ; le premier succès le referme, le premier échec le rouvre (nouveau délai de 15 s) |
| Bulkhead | 20 appels simultanés au plus par service appelé |
| Métriques | `circuit_breaker_state{target}` (0 fermé, 1 demi-ouvert, 2 ouvert), `outbound_calls_total{target,outcome}` |

Un 4xx (409, 402) n'est pas un échec pour le disjoncteur. L'état est en mémoire du processus.

**PHP** (`libs/php/watchstore-common/src/ResilientClient.php`), utilisé par le catalogue vers inventory et
orders : timeout 2 s, 2 retries (Symfony `RetryableHttpClient`), disjoncteur Ganesha en stratégie « taux » :
ouvert si au moins 50 % d'échecs sur 30 s dès 5 appels, demi-ouvert après 15 s. Comme PHP ne garde rien
en mémoire entre deux requêtes, l'état du disjoncteur est dans **Redis**.

Démonstration : `make chaos-stock` arrête Inventory 60 s ; les commandes reçoivent 503, puis le
disjoncteur s'ouvre (`circuit_breaker_state=2`, visible dans Grafana).

### Limites connues

- **Réconciliation** (tâches de fond, `watchstore_common.periodic`) :
  - Inventory libère toutes les 60 s les réservations dont `expires_at` (15 min) est passé : statut `expired`,
    stock rendu, événement `stock_released` avec `reason: "expired"`.
  - Orders reprend toutes les 60 s les commandes `pending` depuis plus de 2 min (un seul réplica à la fois, verrou
    PostgreSQL) : paiement capturé → confirmation rejouée puis `paid` ; paiement refusé ou absent → libération
    puis `payment_failed`. Réglages : `ORDERS_RECONCILE_*` et `INVENTORY_RESERVATION_SWEEP_*` (0 = désactivé).
  - Si `confirm` échoue juste après un paiement capturé, l'API répond **202** (commande en cours de finalisation)
    et la réconciliation la termine.
- Pas d'API de remboursement : une annulation après paiement, ou un paiement capturé dont la réservation a
  expiré, produit seulement `refund_required` (événement ou journal d'audit) à traiter à la main.

---

## 7. Outbox et CDC (Debezium)

Problème résolu : publier un événement **si et seulement si** la transaction métier est validée, sans
écrire à la fois en base et dans Kafka (ADR-018). Le service écrit dans sa table `outbox` dans la même
transaction ; Debezium lit le journal (WAL) de PostgreSQL et publie dans Kafka.

### Les tables outbox (`data/databases/postgres/sql/01_orders.sql`, `02_inventory.sql`, `03_payments.sql`)

Une table `outbox` par schéma (`orders`, `inventory`, `payments`) :

| Colonne | Rôle |
|---|---|
| `event_id` | identifiant unique, recopié en en-tête Kafka |
| `aggregate_type` | valeur par défaut `orders`, `inventory` ou `payments` : **sert au routage** vers `watchstore.<aggregate_type>.v1` |
| `aggregate_id` | **clé du message Kafka** (order_id pour orders et payments, warehouse_id pour inventory) |
| `event_type` | ex. `order_created`, recopié en en-tête Kafka |
| `payload` | `jsonb` contenant **l'enveloppe complète** de l'événement |

Prérequis côté PostgreSQL : `wal_level=logical` (commande du conteneur, `data/databases/compose.yaml`), la
publication `watchstore_outbox` sur les trois tables (`data/databases/postgres/sql/08_publication_cdc.sql`), le rôle
`svc_cdc` avec `REPLICATION` et `SELECT` sur les outbox (`00_roles_and_schemas.sh` et scripts 01 à 03).

**Maintenance** (`data/databases/postgres/sql/10_maintenance.sql`, appelée par le cron) : `purge_outbox()` dans chaque schéma
supprime les lignes outbox de plus de 7 jours (rien tant que le slot de réplication Debezium n'existe pas), et
`orders.create_future_partitions(n)` crée à l'avance les partitions mensuelles de `orders` et `order_lines`.

### Connecteurs (`data/kafka/connect/connectors/*.json`)

Le conteneur `connect-init` exécute `data/kafka/connect/register.sh` : il attend l'API de Kafka Connect,
`POST` chaque fichier JSON, et en cas de 409 (connecteur existant) le supprime puis le recrée pour appliquer
la configuration du fichier ; Debezium reprend à ses offsets, conservés sous le même nom. Les mots de passe
ne sont pas dans les JSON : `${file:/run/secrets/connect.properties:CDC_DB_PWD}` (fichier généré par
`make init`).

**`watchstore-postgres-outbox`** (`postgres-outbox.json`) :

- `PostgresConnector`, plugin `pgoutput`, publication `watchstore_outbox` (non créée par Debezium :
  `publication.autocreate.mode=disabled`), slot `watchstore_outbox_slot`, tables
  `orders.outbox,inventory.outbox,payments.outbox`.
- Transformation `EventRouter` (outbox event router de Debezium) :
  - `route.by.field=aggregate_type` et `route.topic.replacement=watchstore.${routedByValue}.v1` :
    une ligne de `orders.outbox` part dans `watchstore.orders.v1`, etc. ;
  - clé du message = `aggregate_id` (convertisseur `StringConverter`) ;
  - valeur = colonne `payload` ; `event_type` et `event_id` en en-têtes Kafka ;
  - **`table.expand.json.payload=true`**.
- Producteur idempotent (`producer.override.enable.idempotence=true`).

**Pourquoi `expand.json.payload` est indispensable.** Debezium transmet une colonne `jsonb` comme une
**chaîne de caractères**. Sans cette option, le message Kafka contient une chaîne JSON échappée
(`"{\"event_id\": ...}"`) au lieu d'un objet. Spark Structured Streaming ne trouve pas les champs de l'enveloppe,
écarte le message et l'envoie dans la file des rejets `<topic>.dlq` : aucun KPI, aucune alerte. Avec l'option,
l'EventRouter analyse le JSON et publie l'objet tel quel.

**`watchstore-mongo-catalog`** (`mongo-catalog.json`) : change stream de `catalog.products`
(`capture.mode=change_streams_update_full`, document complet à chaque mise à jour), transformation
`ExtractNewDocumentState` (document « à plat » + champs `__op` et `__ts_ms`), tout routé vers
`watchstore.catalog.v1`, clé = identifiant du document. Ces messages **ne suivent pas** l'enveloppe commune.

### L'enveloppe d'événement (`contracts/events/event_envelope.schema.json`)

```json
{
  "event_id": "uuid, clé de déduplication",
  "event_type": "order_created",
  "event_time": "2026-10-28T14:03:12.345+00:00",
  "source": "orders-service",
  "schema_version": 1,
  "trace_id": "identifiant OpenTelemetry",
  "payload": { "...": "données métier" }
}
```

Champs obligatoires : `event_id`, `event_type`, `event_time`, `source`, `schema_version`, `payload`.
`event_time` est l'**heure métier**, utilisée par les fenêtres et les watermarks de Spark Structured Streaming.
Produite en Python par `envelope()` (`libs/python/.../events.py`), lue en PySpark par
`data/spark-streaming/jobs/common.py` (`parse`) et `data/lakehouse/jobs/staging.py`. Le schéma n'est pas validé à l'exécution.

### Événements produits

| Topic | `event_type` | Contenu du `payload` |
|---|---|---|
| `watchstore.orders.v1` | `order_created` | `order_id`, `customer_id`, `total_cents`, `lines[]` (product_id, quantity, unit_price_cents), `created_at` |
| | `order_paid`, `order_payment_failed`, `order_cancelled` | `order_id`, `status`, `reason` |
| `watchstore.inventory.v1` | `stock_reserved`, `stock_released`, `stock_shipped` (+ `quantity`), `stock_changed` (+ `reason`) | état complet de la ligne : `product_id`, `warehouse_id`, `on_hand`, `reserved`, `available`, `reorder_threshold`, `capacity_units` |
| `watchstore.payments.v1` | `payment_captured`, `payment_refused` | `order_id`, `amount_cents`, `reason`, `customer_id` et `card_fingerprint` quand ils sont fournis (boutique) |
| `watchstore.clickstream.v1` | `product_view`, `add_to_cart`, `checkout_started` | `session_id`, `product_id`, `price_cents`, `quantity` (`source = web`) |

Les événements de stock portent l'état complet de la ligne et la capacité de l'entrepôt : le streaming n'a jamais
besoin d'interroger la base.

---

## 8. Kafka : les topics

Un seul broker en mode KRaft (`apache/kafka`), facteur de réplication 1, **création automatique de topics
désactivée** : les topics sont déclarés dans `data/kafka/topics/topics.txt` et créés par `kafka-init`
(`data/kafka/topics/create-topics.sh`, idempotent). Ajouter un topic : une ligne dans `topics.txt`, puis
`docker compose --profile stream run --rm kafka-init`.

| Topic | Part. | Rétention | Produit par | Consommé par (groupe ou requête) |
|---|---|---|---|---|
| `watchstore.clickstream.v1` | 6 | 7 j | générateur de trafic (`tools/traffic-generator/generate.py`, directement dans Kafka, clé = session) | Spark `abandoned_cart`, lake raw |
| `watchstore.orders.v1` | 3 | 30 j | Debezium (outbox orders : création, paiement, changements de statut) | lake raw uniquement (aucun job temps réel) |
| `watchstore.payments.v1` | 3 | 30 j | Debezium (outbox payments) | Spark `kpi_payments`, `payment_failure_spike`, `order_peak`, `fraud_velocity`, `fraud_amount`, lake raw, `compare_counts.py` |
| `watchstore.inventory.v1` | 3 | 30 j | Debezium (outbox inventory) | Spark `low_stock_alert`, `warehouse_fill`, `kpi_stockout` (taux de rupture), lake raw |
| `watchstore.shipments.v1` | 3 | 30 j | Debezium (outbox orders, `aggregate_type = shipments` : `shipment_created` au passage à `shipped`) | lake raw → `fact_shipments` |
| `watchstore.catalog.v1` | 1 | compacté | Debezium (change stream MongoDB) | lake raw |
| `watchstore.alerts.v1` | 1 | 7 j | Spark Structured Streaming (6 jobs d'alerte, dont la fraude ; au moins une fois) | lake raw (archivage) ; le Dashboard lit les alertes dans PostgreSQL |
| `watchstore.audit.v1` | 1 | 30 j | Fluent Bit (logs `category=audit`) | service Logs (`logs-audit`), lake raw |
| `watchstore.{clickstream,orders,payments,inventory}.v1.dlq` | 1 | 30 j | Spark Structured Streaming (requêtes `dlq_*`, messages illisibles) | personne (à inspecter à la main) |

Une partition unique pour `audit.v1` garantit l'ordre du journal chaîné. Les topics internes de Kafka
Connect (`_connect_configs`, `_connect_offsets`, `_connect_status`) sont créés par Kafka Connect lui-même.

**Les DLQ.** Chaque requête lit son topic à travers `parse` / `valid` (`jobs/common.py`) : un message qui ne se
lit pas comme une enveloppe, ou auquel il manque `event_id`, `event_type`, `event_time` ou `payload`, est écarté. Une
requête DLQ par topic lu (`jobs/dead_letters.py`) l'écrit dans `<topic>.dlq` sous la forme
`{"reason": "...", "raw": "<message d'origine>"}`. Comme aucune requête ne lit `orders.v1`,
`watchstore.orders.v1.dlq` reste vide. Lire une DLQ :

```bash
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic watchstore.payments.v1.dlq --from-beginning --max-messages 5
```

---

## 9. Spark Structured Streaming : le temps réel

Code PySpark : `data/spark-streaming/` (point d'entrée `run_streaming.py`, un module par job dans `jobs/`, briques
communes dans `jobs/common.py`). Un **seul driver** Spark en mode local (`local[2]`) fait tourner les 12 requêtes, dans
le conteneur `spark-streaming` (profil `stream`, image `watchstore/lake:dev` construite par `data/spark/Dockerfile`).
Choix du moteur : ADR-021. Les sorties (tables `analytics`, topic d'alertes, identifiants d'alerte, variables
`ALERT_*`) forment un contrat pour le reste de la plateforme. Référence technique :
[data/spark-streaming/README.md](../data/spark-streaming/README.md).

### Démarrage

Le conteneur lance `spark-submit run_streaming.py` avec les jars Kafka, S3A et JDBC (`STREAMING_PACKAGES`, cache dans le
volume `streaming-ivy`). Il attend la fin de `kafka-init` et `minio-init`, et PostgreSQL sain. Si une requête échoue,
le processus s'arrête et Docker le relance (`restart: unless-stopped`) ; chaque requête reprend depuis son checkpoint.
Interface : http://localhost:4040 (onglet Structured Streaming). État des requêtes : `/status` sur le port 9108
(`docker compose exec spark-streaming curl -s localhost:9108/status`).

### Socle commun (`data/spark-streaming/jobs/common.py`)

- **Source Kafka** : `read_committed`, offsets dans le checkpoint de chaque requête (pas dans un groupe de
  consommateurs), départ au début du topic au premier démarrage, `maxOffsetsPerTrigger` à 20 000.
- **Enveloppe** : `parse` lit `event_id`, `event_type`, `event_time` et `payload`. Un message illisible est écarté ;
  la requête DLQ de son topic l'écrit dans `<topic>.dlq`.
- **Watermarks** sur `event_time` (`withWatermark`), avec la tolérance de retard propre à chaque job.
- **Micro-lots** : déclencheur toutes les 10 s (5 s pour la fraude, 1 s pour le remplissage des entrepôts, 60 s pour les DLQ). Checkpoints dans MinIO
  (`s3a://watchstore-checkpoints/spark-streaming/<requête>`).
- **Règles à état** (seuil franchi puis réarmé, historique d'un client, pic par rapport à une moyenne) : dans
  `foreachBatch`, sur le driver ; état dans un fichier JSON par micro-lot à côté du checkpoint. Un micro-lot rejoué
  repart de l'état du lot précédent.
- **Sinks** :
  - PostgreSQL schéma `analytics`, rôle `svc_analytics` : upsert JDBC (`INSERT ... ON CONFLICT`) sur une clé
    naturelle. Rejouer un micro-lot réécrit les mêmes lignes : **exactement une fois en effet**.
  - Kafka (`alerts.v1`, DLQ) : **au moins une fois** (le sink Kafka de Spark n'est pas transactionnel). Un consommateur
    dédoublonne par `alertId`.
- **Alertes** : identifiant **déterministe** (SHA-1 de `type|sujet|déclencheur`, un rejeu donne le même identifiant) ;
  `ON CONFLICT (alert_id) DO NOTHING` : un rejeu ne crée jamais de doublon en base.

### Les 7 jobs

| Job (module) | Lit | Calcul | Tolérance de retard | Déclencheur | Écrit |
|---|---|---|---|---|---|
| `kpi_realtime` (requête `kpi_payments`) | `payments.v1` | Fenêtre fixe d'**1 min** en temps métier, mode update : `orders_count` = nombre de `payment_captured`, `revenue_cents` = somme des montants capturés, `payment_failures` = nombre de `payment_refused` | **10 min** | 10 s | `analytics.kpi_windows`, upsert sur `(window_start, metric)` |
| `kpi_realtime` (requête `kpi_stockout`) | `inventory.v1` | Dernier disponible par (produit, entrepôt) ; `stockout_rate` pour chaque minute où le stock a bougé | | 10 s | `analytics.kpi_windows` |
| `low_stock_alert` | `inventory.v1` | Par (produit, entrepôt) : alerte quand `available <= reorder_threshold` ; `critical` si `available = 0`, sinon `warning`. État « déjà alerté » (oublié après 7 jours) : une alerte par passage sous le seuil, réarmement quand le stock remonte | | 10 s | `analytics.alerts` + `alerts.v1` |
| `payment_failure_spike` | `payments.v1` | Fenêtre glissante de **5 min**, pas d'1 min : alerte `critical` si au moins 5 refus et un taux de refus d'au moins 30 % | 2 min | 10 s | `analytics.alerts` + `alerts.v1` |
| `abandoned_cart` | `clickstream.v1` | `session_window` par `session_id`, 30 min d'inactivité : alerte `info` si ajout au panier, pas de `checkout_started`, et panier d'au moins 100 € | 5 min | 10 s | `analytics.alerts` + `alerts.v1` |
| `warehouse_fill` | `inventory.v1` | Par entrepôt : somme des `on_hand` (dernière valeur connue par produit) / capacité, une valeur par minute où le stock a bougé ; alerte `warning` au-dessus de 90 % | | 10 s | `analytics.warehouse_fill`, upsert sur `(warehouse_id, window_start)` ; alerte `warehouse_saturation` |
| `order_peak` | `payments.v1` | `payment_captured` par minute ; alerte `warning` `order_peak` si les 5 dernières minutes font au moins 3 × la moyenne des 30 précédentes et au moins 20 commandes | 2 min | 10 s | `analytics.alerts` + `alerts.v1` |
| `fraud_detection` (requêtes `fraud_velocity`, `fraud_amount`) | `payments.v1` (événements portant un `customer_id`) | Par client, fenêtre glissante de **10 min**, pas d'1 min : `fraud_repeated_refusals` (au moins 3 refus), `fraud_multiple_cards` (au moins 3 empreintes de carte), `fraud_order_burst` (au moins 6 tentatives), tous `critical` ; état par client : `fraud_abnormal_amount` (`warning`) si montant d'au moins 4 000 € ou, après 3 paiements acceptés, plus de 5 × le panier moyen du client | 2 min | 5 s | `analytics.alerts` (`subject_id` = `customer_id`) + `alerts.v1` ; une alerte critique bloque le client à la caisse de la boutique pendant `FRAUD_BLOCK_MINUTES` (30) |

S'y ajoutent trois requêtes DLQ (`dlq_payments`, `dlq_inventory`, `dlq_clickstream`), soit 12 requêtes en tout.

Les seuils sont des variables `ALERT_*` (`ALERT_PAYMENT_MIN_FAILURES`, `ALERT_PAYMENT_MIN_RATIO`,
`ALERT_ORDER_PEAK_*`, `ALERT_CART_MIN_CENTS`, `ALERT_WAREHOUSE_PCT`, `ALERT_FRAUD_*`) : déclarées dans `.env.example`
avec les défauts du code, passées au conteneur `spark-streaming` (`data/spark-streaming/compose.yaml`) et lues par
`jobs/common.py` (vide ou absente = défaut du code). Pour changer un seuil : modifier `.env` puis recréer le conteneur
(`make up-stream`). `data/spark-streaming/alert_rules.yaml` est la **référence documentaire** de ces défauts (non lu par
le code). Changer `ALERT_FRAUD_WINDOW_MIN` change l'état de `fraud_velocity` : effacer son checkpoint.

Remarques honnêtes :

- `order_peak` : pas d'alerte tant que l'historique ne couvre pas la période de référence (35 premières minutes).
  Détail : `docs/streaming/jobs.md`.
- `warehouse_fill` ne connaît que les produits pour lesquels il a déjà vu un événement de stock.
- `stockout_rate` : seuls les couples ayant émis au moins un événement de stock sont comptés. Le panier moyen
  (`avg_basket_cents`) est calculé par le Dashboard, pas par le streaming.
- Un événement plus en retard que la tolérance est ignoré par les fenêtres.
- Spark ne valide pas d'offsets dans un groupe Kafka : le retard des consommateurs (écran Flux) ne montre pas les
  requêtes temps réel. Leur avancement se lit dans `/status` et les métriques `watchstore_streaming_*`.

### À quel rythme les KPI sont mis à jour

`kpi_payments` découpe les paiements en minutes (heure métier) avec une tolérance de **10 minutes** aux événements
tardifs (watermark). La requête est en mode **update** : toutes les 10 s, le micro-lot écrit le TOTAL de chaque minute
touchée.

1. **Pendant la minute** : environ 10 secondes après un paiement, le total de la minute depuis son début est écrit dans
   `analytics.kpi_windows`. Le CA s'affiche donc presque en direct.
2. **Jusqu'à la clôture** : un paiement arrivé en retard (redémarrage de Debezium, rattrapage d'un lag) corrige le total
   de sa minute s'il a moins de 10 minutes de retard.

Chaque écriture est un upsert sur `(window_start, metric)` : la dernière valeur remplace la précédente, rien n'est
compté deux fois. Testé par `data/spark-streaming/tests/test_kpi_realtime.py`.

Ordres de grandeur pour les autres jobs : l'alerte de rupture arrive au micro-lot suivant (aucune fenêtre) ; les
fenêtres en mode append (pic d'échecs de paiement, pic de commandes, fraude, panier abandonné) sont évaluées à leur
clôture, au micro-lot qui suit le passage du watermark ; le panier abandonné arrive environ 35 minutes après le dernier
clic de la session (30 min d'inactivité + 5 min de tolérance).

### Reprise après panne

`make chaos-spark` tue le driver (`kill -9`, `tools/chaos/kill_spark_streaming.sh`) ; Docker le relance et chaque
requête rejoue le micro-lot non commité avec les mêmes offsets. `make check-counts` compare ensuite le nombre de
`payment_captured` dans Kafka et la somme `orders_count` dans PostgreSQL : écart attendu 0 (voir la limite des cibles
`demo` en [section 2](#2-démarrer--profils-docker-compose-et-commandes-make)). Pour rejouer tout l'historique d'une
requête : effacer son dossier dans `watchstore-checkpoints/spark-streaming`.

---

## 10. Service Dashboard

`data/dashboard-api/app/main.py` **ne fait que lire** : il se connecte à PostgreSQL avec le rôle
`svc_analytics` (schéma `analytics`, écrit par Spark Structured Streaming) et interroge Prometheus pour la santé.

| Route | Rôles | Lit | Renvoie |
|---|---|---|---|
| `GET /v1/dashboard/summary` | admin, catalog_manager, analyst, logistics | `kpi_windows` | Totaux depuis minuit (`orders_count`, `revenue_cents`, `payment_failures`), `avg_basket_cents` = CA / commandes, `stockout_rate` (dernière valeur calculée par le streaming), `data_freshness_seconds` = secondes depuis le dernier calcul (`computed_at`), et `previous` : **hier, de minuit à la même heure qu'aujourd'hui** (comparaison à période égale) |
| `GET /v1/dashboard/orders-hourly?day_offset=0` | idem | `kpi_windows` | Une ligne par heure ayant des données (commandes, CA, échecs) ; `day_offset` de 0 (aujourd'hui) à 30 |
| `GET /v1/dashboard/alerts?limit=50` | idem | `alerts` | Dernières alertes (200 au plus) |
| `GET /v1/dashboard/alerts/stream` | idem | `alerts` | **Server-Sent Events** : interroge la table chaque seconde et envoie chaque nouvelle alerte (`event: alert`, `data: {...}`), plus un commentaire `keep-alive` |
| `GET /v1/fraud/customers/{customer_id}` | admin, ou compte technique avec le scope `fraud:read` (`svc-web`, la boutique) | `alerts` (`fraud_*`, `subject_id` = client) | Alertes de fraude récentes du client et `blocked` (alerte critique de moins de `FRAUD_BLOCK_MINUTES`, 30 min) ; lu par `shop` avant chaque paiement |
| `GET /v1/logistics/warehouses/fill-rate` | admin, analyst, logistics | `warehouse_fill` | Dernière mesure de chaque entrepôt (`fill_pct`, `status` `normal` ou `saturation_proche`) |
| `GET /v1/platform/pipeline` | admin | Prometheus, Kafka Connect, `/status` du driver Spark Streaming, `data/cron/ofelia.ini` | Instantané de toute la chaîne pour l'écran Flux : débit et erreurs par service, messages et débit par topic Kafka, retard des groupes de consommateurs, état des connecteurs Debezium, requêtes Spark Structured Streaming (état, micro-lots), jobs du lake (planification, dernier succès, lignes). Les sources sont interrogées en parallèle ; une source muette est listée dans `unavailable` |
| `GET /v1/platform/health` | admin | Prometheus | Pour chaque cible : `up` et la règle `service:error_ratio:5m` ; statut `ok` si la cible répond et a au plus 1 % d'erreurs 5xx sur 5 min, sinon `degraded`. **503** si Prometheus est absent (profil `obs` arrêté) |

Chemin d'une alerte jusqu'à l'écran : événement de stock, outbox, Debezium, `inventory.v1`, Spark Structured
Streaming (requête `low_stock_alert`, micro-lot toutes les 10 s), `INSERT` dans `analytics.alerts`, boucle SSE du
Dashboard (1 s), front.

---

## 11. Front SolidJS

`ui/console/` : SolidJS, `@solidjs/router`, construit par Vite dans l'image `ui/console/` puis servi
par Nginx (application monopage : toute route inconnue renvoie `index.html`). Traefik le sert sur `/` ;
les appels `/v1` vont aux services par la gateway.

- **Contrats d'abord** : `npm run build` lance `scripts/gen-api.mjs`, qui génère les types TypeScript depuis
  `contracts/openapi/*.v1.yaml` (`openapi-typescript`) ; les clients `openapi-fetch` de
  `src/api/client.ts` sont typés par ces contrats. Un contrat modifié casse la compilation du front si le
  code ne suit pas. Le catalogue est appelé en GraphQL (`gql()`, `POST /v1/catalog/graphql`).
- **Session** (`src/lib/auth.ts`) : les jetons sont gardés dans `sessionStorage` ; recharger la page dans le même
  onglet conserve la connexion, tandis que fermer l'onglet efface la session. Le jeton est renouvelé par
  `/v1/auth/refresh` une minute avant son expiration.
- **Mise en page** (`src/App.tsx`) : barre latérale à sections (Pilotage, Ventes, Opérations, Plateforme) avec une
  pastille quand il y a quelque chose à traiter ; en-tête avec fil d'Ariane, palette « Aller à… » (**Ctrl/⌘ + K**),
  indicateur LIVE, horloge, bouton son et **menu de compte** (nom, e-mail, rôles, dates, son, déconnexion).
- **Onglets par rôle**, reflet de la matrice des droits :

  | Onglet | Rôles | Contenu |
  |---|---|---|
  | Vue d'ensemble | admin, catalog_manager, analyst, logistics | 4 KPI comparés à hier à la même heure, commandes par heure (aujourd'hui contre hier), « À traiter », journal des alertes, dernières commandes, stock critique, entrepôts, santé |
  | Commandes | admin, analyst, logistics | Liste et statuts |
  | Catalogue | admin, catalog_manager, analyst, logistics | Fiches produit, filtres, création et modification |
  | Logistique | admin, analyst, logistics | Remplissage des entrepôts |
  | Flux & orchestration | admin | La chaîne en direct (API, Debezium, Kafka, Spark Streaming, lake), rafraîchie toutes les 5 s (`/v1/platform/pipeline`) |
  | Observabilité | admin | Santé, recherche de logs, journal d'audit |
  | Outils | admin | Les consoles (Swagger, Traefik, pgAdmin, Mongo Express, MinIO, Spark UI, Grafana, Jaeger), leur état et un lien direct. Les ports viennent de `/tools.json`, servi par le Nginx du front à partir du `.env` |
  | Comptes & accès | admin | Comptes, rôles à cocher, désactivation, mot de passe, suppression, matrice des permissions, comptes techniques, accès refusés |

  Masquer un onglet n'est qu'un confort d'affichage (`RoleGuard`) : l'API renvoie 403 de toute façon.
- **Alertes sonores** (`src/lib/alerts.ts`) : une seule connexion SSE pour toute la console ; à chaque nouvelle
  alerte, un son généré par le navigateur (Web Audio). **Critique** : double bip aigu, **attention** : un bip,
  **info** : silencieux (paniers abandonnés, trop fréquents). Au plus un son toutes les 3 s, et une notification en bas
  à droite. Le son se coupe dans l'en-tête (réglage gardé par le navigateur) ; « Tester le son » est dans le menu de compte.
- Les compteurs « À traiter » de la barre latérale sont rafraîchis toutes les 20 s (`src/lib/todo.ts`).

---

## 12. Data lake

PySpark 3.5 + Delta Lake 3.2 sur MinIO (image `data/spark/`), code dans `data/lakehouse/`. Buckets créés
par `minio-init` : `watchstore-lake` (tables), `watchstore-checkpoints` (Spark Structured Streaming et ingestion du lake),
`watchstore-media` (images du catalogue), `watchstore-backups` (versionné).

### Zones (`docs/lake/zones.md`, `data/lakehouse/jobs/common.py`)

| Zone | Chemin | Contenu | Écrit par |
|---|---|---|---|
| raw | `s3a://watchstore-lake/raw/kafka/<topic>/ingest_date=AAAA-MM-JJ` | message Kafka brut (clé, valeur, topic, partition, offset, horodatages) | `raw_ingest.py` (continu) |
| staging | `.../staging/<orders|inventory|payments|shipments>/process_date=...` | enveloppe décodée, typée, dédoublonnée sur `event_id` | `staging.py` |
| quarantine | `.../quarantine/<entité>/` | lignes rejetées + liste des règles violées (`_violations`) + `rejected_at` | `staging.py` |
| curated | `.../curated/fact_orders`, `fact_order_lines`, `fact_stock_snapshots`, `fact_shipments`, `dim_date`, `dim_warehouses`, `dim_products` | modèle propre | `curated.py`, `extract_reference.py` |
| consumption | `.../consumption/warehouse_fill_rate`, `daily_sales` | tables prêtes à l'usage | `consumption.py` |

### Ingestion continue : `data/lakehouse/jobs/raw_ingest.py`

Tourne en permanence dans `lake-ingest`. Une requête Structured Streaming par topic (`orders`, `payments`,
`inventory`, `shipments`, `clickstream`, `catalog`, `audit`, `alerts`) lu sur `KAFKA_BOOTSTRAP` (défaut `kafka:9092`),
`read_committed`, déclenchement **toutes les
minutes**, écriture Delta en ajout seul, partitionnée par date d'ingestion, avec un checkpoint par topic
(`s3a://watchstore-checkpoints/lake/raw/<topic>`) : écriture idempotente par micro-lot. La zone raw est la
mémoire longue au-delà de la rétention Kafka.

### Jobs batch et planification (`data/cron/ofelia.ini`)

Le conteneur `cron` (Ofelia) exécute chaque nuit les jobs dans le conteneur au repos `watchstore-lake-batch-1`
(`job-exec`). Format : `secondes minutes heures jour mois jour-de-semaine`. Les conteneurs `cron`, `lake-batch` et
`lake-ingest` reçoivent `TZ` du `.env` : les heures sont locales, et « hier » (`date -d yesterday`) désigne la même
journée que les partitions. Rien n'est planifié entre 02:00 et 03:00 (changement d'heure).

Bug corrigé le 29/10 : Ofelia lit `ofelia.ini` au format gcfg, qui retirait les guillemets doubles des commandes ;
`run-job.sh` était lancé sans argument et **aucun job n'avait jamais tourné**. Les commandes sont maintenant entre
guillemets simples.

| Heure | Job Ofelia | Commande |
|---|---|---|
| 00:10 | `pg-partitions` | `orders.create_future_partitions` (conteneur `postgres`) |
| 00:30 | `extract-reference` | `extract_reference.py` : `inventory.warehouses` vers `curated/dim_warehouses`, `catalog.products` vers `curated/dim_products` (règles de qualité `dim_products` appliquées, rejets en quarantaine) |
| 00:45 | `staging-orders` | `staging.py orders --date <hier>` |
| 00:50 | `staging-inventory` | `staging.py inventory --date <hier>` |
| 00:55 | `staging-payments` | `staging.py payments --date <hier>` |
| 01:00 | `staging-shipments` | `staging.py shipments --date <hier>` |
| 01:10 | `curated` | `curated.py --date <hier>` : `fact_orders`, `fact_order_lines`, `fact_shipments`, `fact_stock_snapshots`, `dim_date`, par `MERGE` idempotent |
| 01:40 | `consumption` | `consumption.py --date <hier>` : `warehouse_fill_rate` et `daily_sales` |
| 03:30 | `maintenance` | `maintenance.py` : `OPTIMIZE` puis `VACUUM` 168 h sur toutes les tables Delta (raw des 8 topics, staging, quarantine, curated, consumption) |
| 04:00 | `catalog-refresh` | `catalog_refresh.py` : écrit `docs/lake/out/catalog.html` |
| 04:30 | `pg-outbox-purge` | `purge_outbox()` dans orders, inventory et payments (conteneur `postgres`) |

`staging.py` écrase la partition de la date traitée (`replaceWhere`) : relancer un job ne crée pas de
doublon.

Chaque job batch pousse `watchstore_batch_last_success_timestamp_seconds` et `watchstore_batch_rows` vers la
**Pushgateway** (profil `obs`), « au mieux » : sans le profil `obs`, un avertissement est journalisé et le job réussit.
L'alerte Prometheus `BatchJobNotSucceeded` se déclenche si un job n'a pas réussi depuis 26 h.

### Qualité (`data/lakehouse/jobs/quality.py`, `data/lakehouse/conf/quality_rules.yaml`)

Appliquée en staging. Chaque règle violée ajoute son nom à la colonne `_violations` ; une règle
**bloquante** (par défaut) envoie la ligne en quarantaine, une règle `blocking: false` est seulement
signalée (suffixe `:warn`). Le rapport `{read, valid, rejected}` est poussé en métrique.

| Jeu | Règles |
|---|---|
| `staging_orders` | `not_null` (event_id, order_id, event_type, event_time) ; `unique` (event_id) ; `range` total_cents de 0 à 100 000 000 ; `allowed` event_type parmi `order_created`, `order_paid`, `order_payment_failed`, `order_cancelled`, `order_status_changed` ; `not_null` customer_key **non bloquante** |
| `fact_stock_snapshots` (staging inventory) | `not_null` (product_id, warehouse_id, on_hand, snapshot_time) ; `range` on_hand ≥ 0 ; `range` capacity_units ≥ 1 ; `referential` warehouse_id |
| `staging_payments` | `not_null` (event_id, order_id, amount_cents) ; `range` amount_cents ≥ 1 ; `allowed` event_type parmi `payment_captured`, `payment_refused` |
| `dim_products` | `unique` product_id ; `range` price_cents ≥ 1 |

Les règles `referential` (valeur absente de la table de référence curated ; règle sautée avec un compteur
`*_skipped` si la table n'existe pas encore) et `freshness` (événement plus vieux que le début du jour traité moins
N heures, ou daté dans le futur) contrôlent maintenant chaque ligne. La clé client `customer_key` est un
HMAC-SHA256 de `customer_id` (avec `PII_HASH_SECRET`) : les événements ne contiennent jamais d'email.

Pas encore faits : les ventes par marque, le bilan Black Friday, le rejeu de la quarantaine.

### Lancer un job à la main

La pile `stream` + `lake` doit tourner :

```bash
make lake-job j="extract_reference.py"
make lake-job j="staging.py orders --date 2026-10-28"
make lake-job j="curated.py --date 2026-10-28"
make lake-job j="consumption.py --date 2026-10-28"
make restore-lake VERSION=3          # historique puis RESTORE de curated/fact_stock_snapshots
```

`make lake-job` exécute `./run-job.sh <job> <arguments>` dans `lake-batch`, qui appelle `spark-submit` avec
les paquets JVM (Delta, Kafka, S3A, JDBC PostgreSQL, MongoDB). Au premier lancement, ces paquets sont
téléchargés : il faut un accès Internet et un peu de patience. Le `--date` est la date d'**ingestion**
(`ingest_date`) des messages dans raw.

---

## 13. Logs et audit

```
conteneurs (stdout) ─ pilote fluentd ─► Fluent Bit ─► Loki (tous les logs, 7 jours)
                                             └─ category=audit ─► Kafka watchstore.audit.v1 ─► service Logs ─► PostgreSQL audit.events
```

1. **Émission** : les services écrivent une ligne JSON par événement sur la sortie standard, au format
   `contracts/logs/log_record.schema.json` (`libs/python/.../logs.py`, `libs/php/.../JsonLogFormatter.php`),
   avec `trace_id` et `category` (`app` par défaut, `audit` pour la sécurité).
2. **Transport** : chaque conteneur (sauf `fluent-bit` et `loki`) utilise le pilote Docker `fluentd`
   vers `localhost:24224`, en mode asynchrone (un collecteur arrêté ne bloque pas les services), étiquette
   `docker.<nom du conteneur>`.
3. **Fluent Bit** (`observability/fluent-bit/`) : déplie le JSON, ou reconnaît par expression régulière les formats
   de Spark (Log4j), PostgreSQL et Kafka ; `normalize.lua` déduit `service` et `language` du nom du conteneur,
   normalise `level` et **masque** emails (sauf `@watchstore.local`), jetons `Bearer`, JWT et numéros de carte.
   Les lignes `category=audit` sont **dupliquées** sous l'étiquette `audit.*`.
4. **Loki** (`observability/loki/loki.yml`) : tous les logs, étiquettes `project`, `service`, `language`, `level`,
   rétention `LOKI_RETENTION=168h`.
5. **Kafka** : les lignes `audit.*` partent dans `watchstore.audit.v1` (producteur idempotent, `acks=all`).
   Sans le profil `stream`, elles restent dans Loki mais n'atteignent pas le journal d'audit.

### Service Logs (`services/logs-service/app/`), réservé au rôle admin

| Route | Effet |
|---|---|
| `GET /v1/logs/search` | Filtres (service, niveau, langage, catégorie, trace_id, texte) **validés un par un** puis traduits en LogQL par `logql.py` : l'utilisateur ne tape jamais de LogQL (pas d'injection). Période d'au plus 24 h, 500 lignes au plus, masquage refait à l'affichage. |
| `GET /v1/logs/trace/{trace_id}` | Toutes les lignes d'une même requête, tous services confondus, sur 24 h, avec le lien Jaeger. |
| `GET /v1/logs/stats` | Lignes par service et par niveau sur une fenêtre (erreurs en tête). |
| `GET /v1/logs/services` | Services connus de Loki. |
| `GET /v1/audit` | Entrées du journal d'audit (filtres `action`, `user_sub`). |
| `GET /v1/audit/verify` | Recalcule toute la chaîne de hachage : `{valid, checked, broken_at_id}`. |

**Journal d'audit chaîné** (`consumer.py`, `audit_chain.py`, `data/databases/postgres/sql/09_audit.sql`) : un
consommateur Kafka (groupe `logs-audit`, `read_committed`, offset validé **après** l'insertion) ajoute chaque
message dans `audit.events`. Chaque entrée stocke `prev_hash` et `hash = SHA-256(prev_hash + entrée en JSON
canonique)` : modifier ou supprimer une ligne casse la chaîne à partir de là. Un verrou de table garantit un
seul écrivain ; `source_key` (empreinte du message) évite les doublons en cas de relecture. Le schéma `audit`
appartient à `postgres` : le rôle `svc_logs` n'a que `SELECT` et `INSERT` (ni `UPDATE`, ni `DELETE`).

Événements d'audit émis aujourd'hui : `login_succeeded`, `login_failed`, `login_rate_limited`,
`service_token_refused`, `admin_user_created`, `admin_role_changed`, `access_denied` (tout refus 401/403).
Auth enregistre en plus les échecs de connexion dans `auth.access_denials`.

---

## 14. Observabilité

Profil `obs`.

- **Prometheus** (`observability/prometheus/prometheus.yml`) : découverte par le socket Docker ; il collecte toutes
  les 5 s chaque conteneur du projet `watchstore` qui porte le label `prometheus.scrape=true`, sur le port
  `prometheus.port` (8000 par défaut) et le chemin `prometheus.path` (`/metrics` par défaut). Les labels
  `service` et `language` viennent des labels Docker. Cibles : les 8 services (dont `shop`), Traefik (8082), Fluent Bit
  (2020), `spark-streaming` (9108), Pushgateway (9091), kafka-exporter (9308). Un nouveau
  service est surveillé sans toucher à cette configuration.
- **Règles** (`observability/prometheus/rules.yml`) : enregistrement `service:error_ratio:5m` (lu par
  `/v1/platform/health`), alertes `ServiceDown`, `ServiceErrorRateHigh` (> 1 % de 5xx), `KafkaConsumerLagHigh`
  (> 1 000 messages). Aucun Alertmanager n'est configuré : les alertes se lisent dans l'interface Prometheus
  (http://localhost:9090/alerts).
- **Pushgateway** : métriques des jobs batch du lake (ils ne vivent pas assez longtemps pour être collectés).
- **Traces** : les services Python exportent leurs traces en OTLP/gRPC vers `otel-collector:4317`
  (instrumentation FastAPI, httpx et asyncpg) ; Traefik aussi. Le catalogue PHP exporte les siennes en
  **OTLP/HTTP** vers `http://otel-collector:4318/v1/traces` (`services/catalog-service/src/Infra/Tracing.php`, envoi par lots ;
  l'adresse gRPC d'`OTLP_ENDPOINT` est convertie en adresse HTTP). Le collecteur (`observability/otel/collector.yml`, entrées
  4317 et 4318) les envoie à **Jaeger** (http://localhost:16686). Le `trace_id` est dans chaque log et dans chaque
  enveloppe d'événement.
- **Grafana** (http://localhost:3000, `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD`) : sources Prometheus,
  Loki, Jaeger et PostgreSQL (`analytics`, rôle en lecture seule `backup_ro`) déclarées automatiquement ;
  tableaux « Santé des services » et « Indicateurs par rôle » (dossier WatchStore,
  `observability/grafana/dashboards/`).

---

## 15. Dépannage

Problèmes réellement rencontrés lors des premiers démarrages, avec leur solution.

### La construction de l'image PHP échoue sur `pecl.php.net` (Docker Desktop sous Linux)

Symptôme : `install-php-extensions` (dans `services/catalog-service/Dockerfile`) ne parvient pas à résoudre
`pecl.php.net`. Cause : le DNS interne de Docker Desktop pendant le build. Solution : un builder BuildKit
avec des serveurs DNS explicites.

```bash
cat > ~/watchstore-buildkitd.toml <<'EOF'
[dns]
  nameservers = ["1.1.1.1", "8.8.8.8"]
EOF
docker buildx create --name watchstore-dns --driver docker-container \
  --buildkitd-config ~/watchstore-buildkitd.toml desktop-linux
make up
```

Le `Makefile` détecte ce builder (`docker buildx inspect watchstore-dns`) et exporte alors
`BUILDX_BUILDER=watchstore-dns` pour toutes les commandes `make`. Hors `make`, préfixez :
`BUILDX_BUILDER=watchstore-dns docker compose build`.

### Conteneurs tués, machine qui rame (mémoire)

La pile complète (`make up-all`) consomme environ **5,7 Go** dans la VM Docker (mesure avec `docker stats` après
`make demo`) ; Spark Structured Streaming tient dans un seul conteneur limité à 1,5 Go (1,1 à 1,25 Go mesurés).
Le socle seul prend environ 1,2 Go : allouez 6 à 8 Go à la VM Docker Desktop (Settings > Resources > Memory).
Chaque gros consommateur a une taille fixée, sans quoi il prendrait une part de la RAM de la VM :

| Composant | Réglage | Où |
|---|---|---|
| MongoDB | `--wiredTigerCacheSizeGB 0.25` | `data/databases/compose.yaml` |
| Kafka | `KAFKA_HEAP_OPTS=-Xms256m -Xmx512m` | `data/kafka/compose.yaml` |
| Kafka Connect (Debezium) | `HEAP_OPTS=-Xms128m -Xmx512m` | `data/kafka/compose.yaml` |
| Spark Structured Streaming | `SPARK_DRIVER_MEMORY=768m`, `STREAMING_JAVA_OPTS` (hors tas borné), `mem_limit: 1536m` | `data/spark-streaming/compose.yaml` |
| Spark du lake | `SPARK_DRIVER_MEMORY` : 512m (`lake-ingest`), 1g (`lake-batch`) | `data/lakehouse/compose.yaml` |
| Jaeger | `MEMORY_MAX_TRACES=10000` | `observability/compose.yaml` |

Un nouveau composant doit suivre la même règle (taille explicite), puis être mesuré avec `docker stats` après
`make up-all`. Si un conteneur est tué (`docker inspect -f '{{.State.OOMKilled}}' <conteneur>`), augmentez son
réglage plutôt que la VM. En cas de mémoire limitée, démarrez par couches (`make up`, puis `make up-stream`...).

### « port is already allocated » (3000, 27017, 5432...)

Un autre programme utilise déjà le port. Changez la variable `*_PORT` correspondante dans `.env` (pas dans
`.env.example`), puis relancez. Exemple : `GRAFANA_PORT=3001`, `MONGO_PORT=27018`. Voir la
[section 3](#3-points-dentrée-ports).

### Les KPI restent à zéro

Dans l'ordre :

1. Spark Structured Streaming tourne-t-il ? `docker compose exec spark-streaming curl -s localhost:9108/status` :
   les 12 requêtes doivent être `RUNNING` (ou http://localhost:4040, onglet Structured Streaming). Sinon :
   `make logs s=spark-streaming` (lire la première trace `ERROR`).
2. Debezium publie-t-il ?
   `docker compose exec kafka-connect curl -s localhost:8083/connectors?expand=status` : les deux
   connecteurs et leurs tâches doivent être `RUNNING`.
3. Les messages partent-ils en DLQ ? Lire `watchstore.payments.v1.dlq` (commande en
   [section 8](#8-kafka--les-topics)). Un message de la forme `"{\"event_id\"...` signale l'absence de
   `transforms.outbox.table.expand.json.payload=true` dans le connecteur (corrigé dans le dépôt ; relancer
   `docker compose --profile stream up connect-init` pour réappliquer la configuration).
4. La requête `kpi_payments` avance-t-elle (nombre de micro-lots dans `/status`) ? Les KPI d'une minute sont écrits
   environ 10 s après un paiement (voir [section 9](#à-quel-rythme-les-kpi-sont-mis-à-jour)). Après une
   modification de `data/spark-streaming/`, reconstruire l'image (`docker compose --profile stream build
   spark-streaming`) puis `make up-stream` : le code est copié dans l'image.
5. Vérification directe :
   `docker compose exec postgres psql -U postgres -d watchstore -c "SELECT metric, max(window_start), sum(value) FROM analytics.kpi_windows GROUP BY 1"`.

### Le générateur reçoit `409 INSUFFICIENT_STOCK`

Le stock initial tient plusieurs heures de démo, mais le générateur finit par vider les références les plus vendues. Réapprovisionnez avec
`PUT /v1/inventory/{product_id}` (rôle `admin` ou `logistics`). `on_hand` est une **valeur absolue**, par
entrepôt :

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"logistics@watchstore.local","password":"<DEMO_PASSWORD du .env>"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
curl -X PUT http://localhost:8080/v1/inventory/WS-000001 -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"reason":"reception","levels":[{"warehouse_id":"WH-REI","on_hand":50},{"warehouse_id":"WH-PAR","on_hand":10}]}'
```

L'événement `stock_changed` qui en résulte réarme aussi l'alerte de rupture (requête `low_stock_alert`).

### `make demo` : « depends on undefined service "kafka" »

Corrigé : les cibles `demo`, `demo-rupture`, `demo-refus` et `check-counts` activent maintenant `stream` et `demo`.

### Autres vérifications utiles

- Le journal d'audit reste vide : le profil `stream` est-il lancé ? (Fluent Bit écrit l'audit dans Kafka.)
- `/v1/platform/health` répond 503 : le profil `obs` (Prometheus) n'est pas lancé.
- Les scripts d'initialisation de PostgreSQL et MongoDB ne s'exécutent que sur un volume **vide** : après
  une modification de `data/databases/postgres/sql/`, il faut `make reset` (efface les données) puis `make up`.
- Un `.env` existant n'est jamais régénéré : une variable ajoutée plus tard dans `.env.example` doit être
  recopiée à la main dans `.env`.

---

## 16. Pour aller plus loin

- Décisions d'architecture : `docs/adr/` (ADR-012 Saga et résilience, ADR-013 JWT et RBAC, ADR-018
  Debezium, ADR-009 exactly-once, ADR-020 logs et audit, ADR-021 Spark Structured Streaming, ADR-022 arborescence...).
- Droits : `docs/security/rbac_matrix.md`. Jobs temps réel : `docs/streaming/jobs.md`. Zones du lake :
  `docs/lake/zones.md`. Chaîne des logs : `docs/logging.md`. Organisation des dossiers et fichiers Compose : `README.md` (racine)
  et `data/README.md` ; ajout d'un service : `scripts/templates/README.md`.
- Contrats : `contracts/` (aussi visibles dans Swagger UI, http://localhost:8083).
