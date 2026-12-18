# watchstore_common (paquet Python) : les modules

## 1. Présentation et rôle

Code du paquet `watchstore_common`, importé par les services Python sous la forme
`from watchstore_common.<module> import ...`. `__init__.py` n'exporte rien : chaque module est importé explicitement.
Les modules sont indépendants du métier ; certains dépendent les uns des autres (voir le diagramme).

## 2. Positionnement dans l'architecture

```mermaid
flowchart TB
  AF["app_factory"] --> LG["logs"]
  AF --> ER["errors"]
  AF --> TE["telemetry"]
  AF --> SE["security"]
  SE --> ER
  SE --> LG
  RS["resilience"] --> ER
  EV["events"] --> ER
  PE["periodic"] --> LG
  ST["service_token"]
  SVC["services/*/app"] --> AF & SE & ER & LG & EV & RS & ST & PE
  TE -->|"OTLP"| OT["otel-collector"]
  ST -->|"HTTP"| AUTH["auth"]
  RS -->|"HTTP"| DEP["services appelés"]
  EV -->|"SQL"| OB[("outbox")]
```

## 3. Structure détaillée

```
watchstore_common/
├── README.md
├── __init__.py
├── app_factory.py
├── errors.py
├── events.py
├── logs.py
├── periodic.py
├── resilience.py
├── security.py
├── service_token.py
└── telemetry.py
```

| Fichier | Rôle | Principaux éléments |
|---|---|---|
| `__init__.py` | Docstring du paquet, aucun export | |
| `app_factory.py` | **Point d'entrée** d'un service : crée l'application FastAPI standard | `BaseServiceSettings`, `create_app(settings, title, version)` |
| `errors.py` | Format d'erreur unique | `ApiError(status, code, message, headers)`, `install_error_handlers`, `current_trace_id` |
| `logs.py` | Logs JSON sur stdout | `JsonFormatter`, `setup_logging`, `log(logger, level, msg, **fields)` |
| `telemetry.py` | Traces, métriques, santé | `setup_telemetry` (OTLP, instrumentations FastAPI/httpx/asyncpg, `/metrics`, `/healthz`) |
| `security.py` | Authentification et RBAC | `Principal`, `JwtVerifier`, `verifier`, `current_principal`, `require_role(*roles, scope=None)` |
| `service_token.py` | Jeton de compte technique (orders, shop) ; Auth en panne > `ApiError` 503 au format commun | `ServiceTokenProvider(auth_url, client_id, api_key, margin_s=60)` |
| `resilience.py` | Appels sortants protégés | `ResilientClient`, `CircuitBreaker`, `State`, métriques `BREAKER_STATE`, `CALLS` |
| `events.py` | Événements et outbox | `envelope(event_type, source, payload)`, `write_outbox(conn, aggregate_id, ...)` |
| `periodic.py` | Tâches de fond | `start_periodic(name, interval_s, job, logger)`, `stop_periodic(task)` |

## 4. Fonctionnement technique et fonctionnel

- **`create_app`** : `setup_logging` > `FastAPI(docs_url="/docs", openapi_url="/openapi.json")` > `install_error_handlers` >
  `setup_telemetry` > `security.verifier = JwtVerifier(clé publique)`.
- **`JwtVerifier`** : `Authorization: Bearer <jwt>` obligatoire ; `jwt.decode` RS256 avec `issuer="watchstore-auth"`,
  `audience="watchstore"`, `require=["exp","sub","roles"]`. Refus : `missing_token`, `expired_token`, `invalid_token`
  (401), `role_not_allowed`, `scope_missing` (403), chacun journalisé `access_denied` avec `category="audit"`.
- **`require_role`** : au moins un rôle commun ; si le principal est `service_account` et qu'un `scope` est demandé, le
  scope doit figurer dans le jeton.
- **`ResilientClient.request`** : disjoncteur consulté avant l'appel ; bulkhead `asyncio.Semaphore(max_concurrency)` ;
  un 5xx est traité comme une erreur ; retry seulement si `idempotent=True`, attente `min(2^n × 0,1 s, 2 s) × [0,5 ; 1,5[` ;
  après le dernier essai ou disjoncteur ouvert : `ApiError(503, "DEPENDENCY_UNAVAILABLE")` avec `Retry-After`.
- **`CircuitBreaker`** : `CLOSED` > `OPEN` après `failure_threshold` échecs consécutifs (ou un échec en `HALF_OPEN`) ;
  `OPEN` > `HALF_OPEN` après `reset_timeout_s` ; un succès referme.
- **`envelope` / `write_outbox`** : `schema_version = 1`, `event_time` en UTC, `trace_id` du span courant ; sans
  `aggregate_type`, la valeur par défaut de la colonne (nom du schéma) choisit le topic.
- **`JsonFormatter`** : niveaux en minuscules, `language = "python"`, `category` = `app` sauf si fourni, champs libres
  fusionnés, `exception` si une trace d'erreur est attachée.
- **`start_periodic`** : `interval_s <= 0` désactive ; premier passage après 50 à 100 % de l'intervalle ; une exception
  est journalisée `<nom>_failed` et la boucle continue.

## 5. Flux de données et interactions

1. Démarrage : `Settings()` (environnement) > `create_app` > lecture de la clé publique.
2. Requête : FastAPI > dépendance `require_role` > `current_principal` > `JwtVerifier` > route.
3. Appel sortant : `ResilientClient.request` > `ServiceTokenProvider()` (POST `/v1/auth/token` si le jeton est absent
   ou expire dans moins de 60 s ; Auth injoignable ou en erreur > `ApiError 503 DEPENDENCY_UNAVAILABLE`) > httpx >
   réponse ou `ApiError 503`.
4. Écriture : transaction du service > `write_outbox` > `outbox` > Debezium > `watchstore.<aggregate_type>.v1`.
5. Log : `log(...)` > `JsonFormatter` > stdout > Fluent Bit.

## 6. Démarrage et exécution

Pas d'exécution directe. Installation : `pip install -e libs/python/watchstore_common` (ou image Docker).
Vérification : `ruff check libs/python`.

| Variable | Module | Défaut |
|---|---|---|
| `SERVICE_NAME`, `DATABASE_URL`, `OTLP_ENDPOINT`, `JWT_PUBLIC_KEY_PATH`, `LOG_LEVEL` | `app_factory.BaseServiceSettings` | (obligatoire), `""`, `otel-collector:4317`, `/run/secrets/jwt_public.pem`, `INFO` |

Les réglages de `ResilientClient` (timeouts, retries, seuils) et de `ServiceTokenProvider` sont passés par le service
appelant (ex. `services/orders-service/app/config.py`), jamais lus ici.

## 7. Exemples pratiques

```python
from watchstore_common.resilience import ResilientClient
from watchstore_common.service_token import ServiceTokenProvider

token = ServiceTokenProvider("http://auth:8000", "svc-orders", api_key)
inventory = ResilientClient("inventory", "http://inventory:8000", connect_timeout=0.5, read_timeout=2.0,
                            max_retries=2, failure_threshold=5, reset_timeout_s=15, max_concurrency=20,
                            token_provider=token)
resp = await inventory.request("POST", "/v1/reservations", idempotent=True,
                               json={...}, headers={"Idempotency-Key": f"resa-{order_id}"})
```

```python
from watchstore_common.logs import log
log(logger, logging.INFO, "admin_user_created", category="audit", user_sub=admin.sub, target=uid)
# {"ts":"...","level":"info","service":"auth","language":"python","category":"audit","msg":"admin_user_created",...}
```

## 8. Guide de navigation et de maintenance

| Comportement à changer | Fichier |
|---|---|
| Endpoints communs (`/healthz`, `/metrics`) | `telemetry.py` |
| Champs de chaque ligne de log | `logs.py` |
| Codes et messages de refus | `security.py` |
| Politique de retry ou de disjoncteur | `resilience.py` |
| Champs de l'enveloppe d'événement | `events.py` + `contracts/events/event_envelope.schema.json` + lecteurs PySpark |

- Garder ces modules sans logique métier (règle du monorepo).
- Le nom des métriques `http_requests_total` et `http_request_duration_seconds` est lu par `observability/prometheus/rules.yml`
  et par le service Dashboard : ne pas le changer sans les adapter.
- Lignes ≤ 180 caractères, règles ruff `E, F, I, B` (`ruff.toml`).

---
Liens : [README parent (watchstore_common)](../../README.md)
