# Service dashboard (Python / FastAPI)

Lecture seule des résultats calculés par Spark Structured Streaming (schéma analytics), flux SSE des alertes et état de fraude d'un client
(lu par la boutique avant le paiement).

| | |
|---|---|
| Contrat | `contracts/openapi/dashboard.v1.yaml` |
| Données | PostgreSQL, schéma `analytics` (rôle `svc_analytics`, partagé avec `spark-streaming` qui y écrit) |
| Modèles | aucun `app/contract_models.py` dans ce service (voir section 8) |
| Transverse | `libs/python/watchstore_common` (app_factory, sécurité, erreurs ; logs et télémétrie via `create_app`) |

## 1. Présentation et rôle

Dashboard est la **couche de restitution** du temps réel : il ne calcule rien et n'écrit rien. Il lit ce que les jobs
Spark Structured Streaming ont écrit dans le schéma `analytics` (KPI à la minute, alertes, remplissage des entrepôts) et le sert au front :

- **Vue d'ensemble** : totaux du jour comparés à hier à heure égale, courbe horaire, dernières alertes ;
- **alertes en direct** en Server-Sent Events (`/v1/dashboard/alerts/stream`), sonores côté front pour les critiques ;
- **Logistique** : taux de remplissage de chaque entrepôt ;
- **Fraude** (`/v1/fraud/customers/{customer_id}`) : alertes `fraud_*` récentes d'un client (écrites par
  le job `fraud_detection`) et verdict `blocked` ; appelé par la boutique (`services/shop-service`) avant de lancer la Saga ;
- **Plateforme** (admin) : santé des cibles Prometheus et instantané de toute la chaîne de données pour l'écran
  « Flux & orchestration » (services, topics Kafka, retards des consommateurs, connecteurs Debezium, requêtes Spark Streaming, jobs du lake).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  K[["Kafka<br/>payments, inventory, clickstream"]] --> F["spark-streaming (7 jobs)"]
  F -->|"JDBC upsert (svc_analytics)"| A[("PostgreSQL analytics<br/>kpi_windows, alerts, warehouse_fill")]
  FE["Front SolidJS"] -->|"HTTP + SSE"| T["Traefik :8080<br/>api-chain"]
  T --> D["dashboard :8000"]
  D -->|"SELECT"| A
  D -->|"HTTP /api/v1/query"| P["Prometheus :9090<br/>(profil obs)"]
  D -->|"HTTP /connectors"| KC["Kafka Connect :8083<br/>(profil stream)"]
  D -->|"HTTP /status"| FJ["spark-streaming :9108<br/>(profil stream)"]
  D -->|"fichier monté"| OF["data/cron/ofelia.ini"]
  SHOP["Boutique services/shop-service<br/>(svc-web, fraud:read)"] -->|"GET /v1/fraud/customers/{id}<br/>direct :8000"| D
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Front via Traefik (`/v1/dashboard`, `/v1/logistics`, `/v1/platform`) | HTTP + JWT, SSE |
| Entrant | Boutique `services/shop-service` (compte `svc-web`, scope `fraud:read`), appel direct `http://dashboard:8000` | HTTP + JWT |
| Sortant | PostgreSQL `analytics` (rôle `svc_analytics`) | SQL (asyncpg) |
| Sortant | Prometheus, Kafka Connect, driver Spark Streaming (`/status`) | HTTP (httpx) |
| Fichier monté | `./data/cron/ofelia.ini` > `/config/ofelia.ini` (lecture seule) | fichier INI |
| Sortant | Logs > Fluent Bit ; traces > otel-collector ; `/metrics` collecté par Prometheus | JSON, OTLP, HTTP |

Le seul service appelant est la boutique (route de fraude) ; Dashboard ne produit aucun événement Kafka. La route
`/v1/fraud` n'est pas déclarée dans les labels Traefik de `compose.yaml` (préfixes `/v1/dashboard`, `/v1/logistics`,
`/v1/platform`) : elle n'est joignable que sur le réseau Docker.

## 3. Structure détaillée

```
data/dashboard-api/
├── README.md
├── compose.yaml
├── pyproject.toml
├── requirements.txt
├── app/
│   ├── main.py            application, lifespan (pool), inclusion des routers
│   ├── core/              config.py (Settings), database.py (pool asyncpg)
│   ├── security/          roles.py (rôles lecteurs)
│   ├── routers/           dashboard.py, logistics.py, fraud.py, platform.py
│   ├── services/          kpi_service.py, fraud_service.py, platform_service.py
│   ├── repositories/      analytics_repository.py (SQL du schéma analytics)
│   └── clients/           prometheus.py, kafka_connect.py, spark_streaming.py
└── tests/
    ├── test_fraud.py      règle de blocage de /v1/fraud/customers/{id}
    └── test_pipeline.py   écran Flux : sources simulées, source injoignable
```

Même découpage que les services de `services/`, avec son équivalent Spring Boot :

| Python (FastAPI) | Spring Boot |
|---|---|
| `app/main.py` (`create_app`, `include_router`, lifespan) | classe `@SpringBootApplication` |
| `app/core/config.py` (`Settings`, pydantic-settings) | `@ConfigurationProperties`, `application.yml` |
| `app/core/database.py` (pool asyncpg) | `DataSource` (HikariCP) |
| `app/routers/` (`APIRouter`) | `@RestController` |
| `app/services/` | `@Service` |
| `app/repositories/` (SQL asyncpg) | `@Repository` (JdbcTemplate) |
| `app/clients/` (httpx) | `RestClient` / `WebClient` |
| `app/security/roles.py` + `require_role` | `@PreAuthorize("hasAnyRole(...)")` |

Pas de `schemas/` ni d'`exceptions/` : le contrat n'a pas de schéma nommé et les erreurs viennent de
`watchstore_common.errors.ApiError`.

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : image construite depuis `data/dashboard-api/Dockerfile`, `DATABASE_URL` (`svc_analytics`), `PROMETHEUS_URL`, `KAFKA_CONNECT_URL`, `SPARK_STREAMING_URL`, `FRAUD_BLOCK_MINUTES`, montage d'`ofelia.ini`, routeur Traefik sur les trois préfixes, labels Prometheus. |
| `pyproject.toml` | **Config** de développement et pytest (non utilisé par l'image). |
| `requirements.txt` | uvicorn ; le reste vient de `libs/python`. |
| `app/` | Code (voir [app/README.md](app/README.md)) ; **point d'entrée** `app/main.py`, configuration dans `app/core/config.py`. |
| `tests/` | Règle de blocage de la route de fraude et écran Flux (voir [tests/README.md](tests/README.md)), lancés par `make test` et la CI. |

## 4. Fonctionnement technique et fonctionnel

| Route | Rôles | Lit | Renvoie |
|---|---|---|---|
| `GET /v1/dashboard/summary` | admin, catalog_manager, analyst, logistics | `kpi_windows` | `orders_count`, `revenue_cents`, `avg_basket_cents` (= CA / commandes), `payment_failures` depuis minuit ; `stockout_rate` (dernière valeur) ; `data_freshness_seconds` (âge du dernier `computed_at`) ; `previous` = hier de minuit à la même heure |
| `GET /v1/dashboard/orders-hourly?day_offset=0` | idem | `kpi_windows` | Une ligne par heure ayant des données (`hour`, `orders`, `revenue_cents`, `payment_failures`), `day_offset` borné à 0..30 |
| `GET /v1/dashboard/alerts?limit=50` | idem | `alerts` | Dernières alertes, 200 au plus |
| `GET /v1/dashboard/alerts/stream` | idem | `alerts` | SSE : `event: alert` + `data: {...}` pour chaque alerte plus récente que la dernière vue, `: keep-alive` chaque seconde |
| `GET /v1/logistics/warehouses/fill-rate` | admin, analyst, logistics | `warehouse_fill` | Dernière mesure de chaque entrepôt (`fill_pct`, `status` `normal` ou `saturation_proche`) |
| `GET /v1/platform/health` | admin | Prometheus | Par cible : `target`, `job`, `service`, `language`, `status` (`ok` si `up=1` et ratio 5xx ≤ 1 %, sinon `degraded`) ; **503** `DEPENDENCY_UNAVAILABLE` si Prometheus est injoignable |
| `GET /v1/platform/pipeline` | admin | Prometheus, Kafka Connect, driver Spark Streaming, `ofelia.ini` | `services`, `topics`, `consumers`, `connectors`, `streaming`, `lake`, `unavailable` |
| `GET /v1/fraud/customers/{customer_id}` | admin, service_account (scope `fraud:read`) | `alerts` (`subject_id` = client, `alert_type LIKE 'fraud\_%'`, moins de `FRAUD_BLOCK_MINUTES`) | `customer_id`, `blocked` (au moins une alerte `critical`), `blocked_until` (dernière critique + `FRAUD_BLOCK_MINUTES`, ou `null`), `alerts` (20 au plus, les plus récentes) |

Règles : les sommes de KPI ne portent que sur `orders_count`, `revenue_cents`, `payment_failures` (les jobs n'écrivent jamais
`avg_basket_cents`) ; `pipeline` interroge les trois sources en parallèle (`asyncio.gather(..., return_exceptions=True)`)
et liste une source en échec dans `unavailable` au lieu d'échouer ; `streaming` donne, par requête Spark, le topic lu, l'état, le nombre de micro-lots et le débit ; le planning
Ofelia `0 15 1 * * *` est traduit en « tous les jours à 01:15 ». Fraude : seules les alertes critiques
(`fraud_repeated_refusals`, `fraud_multiple_cards`, `fraud_order_burst`) bloquent ; `fraud_abnormal_amount` (warning) est
renvoyée dans `alerts` sans bloquer. L'index `idx_alerts_subject (subject_id, detected_at DESC)` sert cette requête.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant I as Inventory (outbox)
  participant K as Kafka inventory.v1
  participant F as Spark low_stock_alert
  participant A as analytics.alerts
  participant D as Dashboard (SSE)
  participant B as Navigateur
  B->>D: GET /v1/dashboard/alerts/stream (fetch en flux + Bearer)
  I->>K: stock_reserved (Debezium)
  K->>F: événement
  F->>A: INSERT alerte (micro-lot toutes les 10 s)
  loop chaque seconde
    D->>A: SELECT * FROM alerts WHERE detected_at > dernier vu
    D-->>B: event: alert / data: {...}
  end
```

Le front n'utilise pas `EventSource` (pas d'en-tête `Authorization` possible) mais `fetch` en flux
(`ui/console/src/lib/sse.ts`) et se reconnecte après 2 s.

## 6. Démarrage et exécution

Socle (`make up`) : le service démarre mais les KPI restent vides sans Spark Streaming. `make up-stream` alimente `analytics` ;
`make up-obs` active `/v1/platform/health` et la partie Prometheus de `/v1/platform/pipeline`.

```bash
docker compose up -d --build dashboard      # ou make restart s=dashboard
cd data/dashboard-api && pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q      # 7 tests
```

| Variable | Rôle | Défaut |
|---|---|---|
| `DATABASE_URL` | `postgresql://svc_analytics:${ANALYTICS_DB_PWD}@postgres:5432/${POSTGRES_DB}` | (compose) |
| `ANALYTICS_DB_PWD` | Mot de passe du rôle `svc_analytics` | `CHANGE_ME` (`.env.example`) |
| `PROMETHEUS_URL` | Santé et métriques | `http://prometheus:9090` |
| `KAFKA_CONNECT_URL` | État des connecteurs Debezium | `http://kafka-connect:8083` |
| `SPARK_STREAMING_URL` | Requêtes de streaming et micro-lots (`/status`) | `http://spark-streaming:9108` |
| `OFELIA_CONFIG` | Planning des jobs du lake (code) | `/config/ofelia.ini` |
| `FRAUD_BLOCK_MINUTES` | Durée de blocage d'un client après une alerte de fraude critique (`.env`, passée par le compose) | `30` |
| `JWT_PUBLIC_KEY_PATH`, `OTLP_ENDPOINT`, `LOG_LEVEL`, `TZ` | Communs | `/run/secrets/jwt_public.pem`, `otel-collector:4317`, `INFO`, `Europe/Paris` |

## 7. Exemples pratiques

```bash
TOKEN=...   # jeton d'un compte analyst ou admin
curl -s localhost:8080/v1/dashboard/summary -H "Authorization: Bearer $TOKEN"
# {"orders_count":42,"revenue_cents":1835000,"avg_basket_cents":43690,"payment_failures":3,
#  "stockout_rate":0.02,"data_freshness_seconds":640,"previous":{...}}
curl -s "localhost:8080/v1/dashboard/orders-hourly?day_offset=1" -H "Authorization: Bearer $TOKEN"
curl -N localhost:8080/v1/dashboard/alerts/stream -H "Authorization: Bearer $TOKEN"
# : keep-alive
# event: alert
# data: {"alert_id":"...","alert_type":"low_stock","severity":"critical",...}
make demo-rupture        # provoque une alerte de rupture visible dans le flux

# État de fraude d'un client (jeton admin ; depuis l'hôte la route n'est pas exposée par Traefik)
docker compose exec dashboard python -c "import httpx,sys; print(httpx.get('http://localhost:8000/v1/fraud/customers/<uuid>', \
  headers={'Authorization': 'Bearer <jeton>'}).text)"
# {"customer_id":"<uuid>","blocked":true,"blocked_until":"2026-11-05T10:42:00+00:00",
#  "alerts":[{"alert_type":"fraud_repeated_refusals","severity":"critical","message":"3 paiements refusés en 10 min ...",...}]}
```

```sql
-- Ce que lit le résumé (pgAdmin, base watchstore)
SELECT metric, SUM(value) FROM analytics.kpi_windows
WHERE window_start >= date_trunc('day', now()) GROUP BY metric;
```

| Pour… | Ouvrir |
|---|---|
| Ajouter un indicateur | `data/spark-streaming/jobs/` (calcul), `data/databases/postgres/sql/05_analytics.sql` (contrainte `metric`), puis `app/repositories/` et `app/services/` |
| Changer la règle « dégradé » | `app/services/platform_service.py` (`health`) et `observability/prometheus/rules.yml` (`service:error_ratio:5m`) |
| Ajouter une source à l'écran Flux | `app/clients/`, `app/services/platform_service.py` (`pipeline`) et `ui/console/src/pages/Flow.tsx` |
| Changer la durée ou la règle de blocage fraude | `app/services/fraud_service.py`, `app/core/config.py` (`fraud_block_minutes`) ; règles de détection dans `data/spark-streaming/jobs/fraud_detection.py` |

## 8. Guide de navigation et de maintenance

- **Logs** : `make logs s=dashboard` ; Loki `{service="dashboard"}`.
- **KPI à zéro** : profil `stream` absent, ou conteneur `spark-streaming` arrêté (les KPI d'une minute sont écrits
  au plus tard une dizaine de secondes après un paiement, voir `data/spark-streaming/README.md`) ; `data_freshness_seconds` indique l'âge du
  dernier calcul.
- **`/v1/platform/health` en 503** : profil `obs` arrêté.
- **`unavailable` non vide** dans `/v1/platform/pipeline` : la source citée n'est pas lancée (profil `obs` ou `stream`).
- Chaque client SSE ouvert garde une boucle qui interroge PostgreSQL chaque seconde (pool de 5 connexions au plus).
- La route `/v1/fraud/customers/{customer_id}` et le scope `fraud:read` sont décrits dans
  `contracts/openapi/dashboard.v1.yaml` et `docs/security/rbac_matrix.md` ; elle n'a pas de route Traefik (appel
  interne de `shop` sur `http://dashboard:8000`).
- Pas d'`app/contract_models.py` : le contrat ne déclare que des schémas en ligne (aucun `components/schemas`), donc
  datamodel-codegen ne produit aucun modèle et `make gen` comme la CI passent ce service. Ajouter un schéma nommé au
  contrat impose de lancer `make gen` et de versionner le fichier produit.

---
Liens : [README parent (services)](../README.md) · [app/](app/README.md) · [tests/](tests/README.md)
