# data/dashboard-api/app : code du service Dashboard

## 1. Présentation et rôle

Paquet Python `app`, chargé par uvicorn (`app.main:app`, port 8000) dans l'image Python commune.
Le code suit le découpage des services de `services/` : routers, services, repositories, clients, core, security.
Le service lit le schéma `analytics` (écrit par Spark Structured Streaming), sert le flux SSE des alertes, l'état de
fraude d'un client (appelé par la boutique), la santé et l'écran Flux.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik"] -->|"HTTP / SSE"| R["routers/"]
  SHOP["services/shop-service (svc-web)"] -->|"GET /v1/fraud/customers/{id}"| R
  R --> S["services/"]
  S --> REPO["repositories/"] -->|"SQL"| A[("analytics")]
  S --> C["clients/"]
  C -->|"HTTP"| P["Prometheus"]
  C -->|"HTTP"| KC["Kafka Connect"]
  C -->|"HTTP /status"| SP["spark-streaming :9108"]
  S -->|"configparser"| OF["/config/ofelia.ini"]
  R --> LIB["watchstore_common<br/>app_factory, security, errors"]
```

## 3. Structure détaillée

```
app/
├── __init__.py
├── main.py
├── core/          __init__.py, config.py, database.py
├── security/      __init__.py, roles.py
├── routers/       __init__.py, dashboard.py, logistics.py, fraud.py, platform.py
├── services/      __init__.py, kpi_service.py, fraud_service.py, platform_service.py
├── repositories/  __init__.py, analytics_repository.py
└── clients/       __init__.py, prometheus.py, kafka_connect.py, spark_streaming.py
```

| Fichier | Rôle | Équivalent Spring Boot |
|---|---|---|
| `main.py` | **Point d'entrée** : `create_app`, lifespan (pool asyncpg 1 à 5), inclusion des quatre routers ; réexporte `app` et `settings`. | `@SpringBootApplication` |
| `core/config.py` | `Settings` (URL Prometheus, Kafka Connect, Spark Streaming, chemin Ofelia, `fraud_block_minutes`) et l'instance `settings`. | `@ConfigurationProperties` |
| `core/database.py` | `create_pool(settings)`. | `DataSource` |
| `security/roles.py` | `ALL_READERS`, `LOGISTICS_READERS`. | rôles de `@PreAuthorize` |
| `routers/dashboard.py` | `/v1/dashboard/summary`, `orders-hourly`, `alerts`, `alerts/stream` (SSE). | `@RestController` |
| `routers/logistics.py` | `/v1/logistics/warehouses/fill-rate`. | `@RestController` |
| `routers/fraud.py` | `/v1/fraud/customers/{customer_id}`. | `@RestController` |
| `routers/platform.py` | `/v1/platform/health`, `/v1/platform/pipeline`. | `@RestController` |
| `services/kpi_service.py` | Totaux du jour, comparaison à hier, panier moyen, fraîcheur, courbe horaire. | `@Service` |
| `services/fraud_service.py` | Règle de blocage (`blocked`, `blocked_until`). | `@Service` |
| `services/platform_service.py` | `health`, `pipeline` (trois sources en parallèle), `schedule`, `lake_jobs`. | `@Service` |
| `repositories/analytics_repository.py` | Toutes les requêtes SQL sur `kpi_windows`, `alerts`, `warehouse_fill`. | `@Repository` |
| `clients/*.py` | Appels HTTP sortants (httpx). | `RestClient` |

## 4. Fonctionnement technique et fonctionnel

| Fonction | Responsabilité |
|---|---|
| `kpi_service.totals(pool, start_sql, end_sql)` | Somme des métriques entre deux expressions SQL fixes (pas de saisie utilisateur) et heure du dernier calcul. |
| `kpi_service.summary(pool)` | Aujourd'hui, hier à heure égale, dernier `stockout_rate`, fraîcheur des données. |
| `kpi_service.hourly(pool, day_offset)` | Agrégation par heure, `day_offset` borné à 0..30. |
| `fraud_service.status(pool, customer_id)` | Alertes `fraud_*` des `fraud_block_minutes` dernières minutes (20 au plus) ; `blocked` = au moins une `critical`. |
| `routers/dashboard.alerts_stream` | Générateur SSE : part du `MAX(detected_at)` courant, interroge chaque seconde. |
| `platform_service.health()` | Prometheus `up` et `service:error_ratio:5m` ; seuil 1 % ; 503 si Prometheus est injoignable. |
| `platform_service.pipeline(client)` | Prometheus (services, topics, retards, métriques batch du lake), Kafka Connect (connecteurs), Spark Streaming (`streaming` : une entrée par requête) ; une source en échec va dans `unavailable`. |

Les tables sont nommées sans préfixe : le `search_path` du rôle `svc_analytics` vaut `analytics`.

## 5. Flux de données et interactions

Requête > router (`require_role`, JWT revérifié) > service > repository (SQL) ou client (HTTP) > dictionnaires >
JSON (ou flux `text/event-stream`). Le pool est lu dans `request.app.state.pool`.

## 6. Démarrage et exécution

Lancé par `docker compose up -d dashboard` (variables dans `../compose.yaml`). En local : `uvicorn app.main:app --port 8000`
depuis `data/dashboard-api`, avec `DATABASE_URL`, `JWT_PUBLIC_KEY_PATH` et, si besoin, `PROMETHEUS_URL`,
`KAFKA_CONNECT_URL`, `SPARK_STREAMING_URL`, `OFELIA_CONFIG`.

| Variable | Rôle | Défaut (`core/config.py`) |
|---|---|---|
| `PROMETHEUS_URL` | Prometheus | `http://prometheus:9090` |
| `KAFKA_CONNECT_URL` | Kafka Connect | `http://kafka-connect:8083` |
| `SPARK_STREAMING_URL` | Driver Spark Structured Streaming | `http://spark-streaming:9108` |
| `OFELIA_CONFIG` | Fichier Ofelia | `/config/ofelia.ini` |
| `FRAUD_BLOCK_MINUTES` | Durée de blocage après une alerte de fraude critique | `30` |

## 7. Exemples pratiques

```bash
curl -s localhost:8080/v1/platform/pipeline -H "Authorization: Bearer $ADMIN_TOKEN" | jq '.unavailable, .streaming[0]'
# []
# {"name":"abandoned_cart","topic":"watchstore.clickstream.v1","state":"RUNNING","batches":27,...}
```

| Pour… | Ouvrir |
|---|---|
| Nouvelle route de lecture | `routers/` puis `services/` et `repositories/` (après `contracts/openapi/dashboard.v1.yaml`) |
| Nouvelle source de l'écran Flux | `clients/`, puis `services/platform_service.py` (`pipeline`) |
| Règle de blocage fraude | `services/fraud_service.py` |

## 8. Guide de navigation et de maintenance

- Ne jamais insérer de paramètre utilisateur dans les fragments SQL de `kpi_totals` : ils sont écrits en dur.
- Les routers ne contiennent ni SQL ni logique : ils passent le pool au service.
- Logs : `docker compose logs -f dashboard`.

---
Liens : [README parent (data/dashboard-api)](../README.md)
