# libs/python/watchstore_common : bibliothèque commune des services Python

## 1. Présentation et rôle

Distribution Python `watchstore-common` (paquet importé `watchstore_common`, version 1.0.0, Python ≥ 3.12). Elle donne
à chaque service FastAPI les mêmes conventions sans copier de code :

- création de l'application (`create_app`) avec logs JSON, `/healthz`, `/metrics`, traces OTLP et format d'erreur commun ;
- vérification des JWT RS256 émis par Auth et contrôle des rôles et scopes (`require_role`) ;
- client HTTP résilient (timeout, retry, disjoncteur, bulkhead) et jeton de compte technique ;
- enveloppe d'événement et écriture dans la table `outbox` (pattern outbox + Debezium) ;
- tâches de fond périodiques.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  WC["watchstore_common"]
  WC --> ORD["orders<br/>app_factory, security, errors, logs,<br/>events, periodic, resilience, service_token"]
  WC --> INV["inventory<br/>app_factory, security, errors, logs,<br/>events, periodic"]
  WC --> PAY["payments<br/>app_factory, security, errors, events"]
  WC --> AUTH["auth<br/>app_factory, security, errors, logs"]
  WC --> DASH["dashboard<br/>app_factory, security, errors"]
  WC --> LOGS["logs<br/>app_factory, security, errors, logs"]
  WC --> SHOP["shop<br/>app_factory, errors, logs,<br/>resilience, service_token"]
  WC -->|"POST /v1/auth/token"| A["auth (service)"]
  WC -->|"OTLP gRPC"| OT["otel-collector:4317"]
  WC -->|"stdout JSON"| FB["Fluent Bit"]
  WC -->|"INSERT outbox"| PG[("PostgreSQL")]
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Les 6 services Python (imports), les Dockerfile des services Python, la CI | Python |
| Sortant | Auth (`service_token`), services appelés (`resilience`) | HTTP (httpx) |
| Sortant | Collecteur OpenTelemetry (`telemetry`) | OTLP gRPC |
| Sortant | Table `outbox` du schéma du service (`events`) | SQL (connexion fournie par le service) |
| Sortant | Sortie standard (`logs`) > Fluent Bit > Loki / Kafka `watchstore.audit.v1` | JSON |
| Fichier | Clé publique `JWT_PUBLIC_KEY_PATH` (`app_factory`) | lecture |

## 3. Structure détaillée

```
watchstore_common/
├── README.md
├── pyproject.toml
└── src/
    └── watchstore_common/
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

| Élément | Rôle |
|---|---|
| `pyproject.toml` | **Config** : métadonnées, dépendances (fastapi, httpx, pydantic-settings, pyjwt[crypto], prometheus-fastapi-instrumentator, prometheus-client, opentelemetry-*, asyncpg), build hatchling, paquet `src/watchstore_common`. |
| `src/` | Disposition « src » : dossier intermédiaire sans README. |
| `src/watchstore_common/` | Code de la bibliothèque, détaillé dans [son README](src/watchstore_common/README.md). |

## 4. Fonctionnement technique et fonctionnel

| Module | Responsabilité principale |
|---|---|
| `app_factory` | `BaseServiceSettings`, `create_app()` |
| `errors` | `ApiError`, réponse `{code, message, trace_id}`, `current_trace_id()` |
| `logs` | `JsonFormatter`, `setup_logging()`, `log()` |
| `telemetry` | traces OTLP, `/metrics`, `/healthz` |
| `security` | `JwtVerifier`, `Principal`, `current_principal`, `require_role` |
| `service_token` | `ServiceTokenProvider` (cache jusqu'à 60 s avant expiration ; Auth injoignable ou en erreur > `ApiError` 503 `DEPENDENCY_UNAVAILABLE`) |
| `resilience` | `ResilientClient`, `CircuitBreaker`, métriques `circuit_breaker_state`, `outbound_calls_total` |
| `events` | `envelope()`, `write_outbox()` |
| `periodic` | `start_periodic()`, `stop_periodic()` |

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant R as Requête
  participant F as FastAPI (create_app)
  participant S as security.require_role
  participant M as Code métier du service
  participant RC as resilience.ResilientClient
  participant DB as outbox
  R->>F: HTTP + Bearer
  F->>S: JwtVerifier (clé publique)
  S-->>F: Principal ou ApiError 401/403 (log audit)
  F->>M: route
  M->>RC: appel d'un autre service (jeton svc via ServiceTokenProvider)
  M->>DB: write_outbox dans la transaction
  F-->>R: JSON ou {code, message, trace_id}
```

## 6. Démarrage et exécution

```bash
pip install -e libs/python/watchstore_common      # dépendances comprises
ruff check libs/python
cd services/orders-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q   # tests d'un service qui l'utilise
```

Variables lues par `BaseServiceSettings` (tout service en hérite) :

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | Nom dans les logs, traces, `/healthz` | aucun (obligatoire ; chaque `Settings` de service le fixe) |
| `DATABASE_URL` | DSN PostgreSQL du service | `""` |
| `OTLP_ENDPOINT` | Collecteur de traces | `otel-collector:4317` |
| `JWT_PUBLIC_KEY_PATH` | Clé publique RS256 | `/run/secrets/jwt_public.pem` |
| `LOG_LEVEL` | Niveau de log | `INFO` |

## 7. Exemples pratiques

```python
from watchstore_common.app_factory import BaseServiceSettings, create_app
from watchstore_common.security import require_role
from watchstore_common.events import write_outbox

class Settings(BaseServiceSettings):
    service_name: str = "search"

app = create_app(Settings(), title="WatchStore Search API")

@app.post("/v1/search/reindex", dependencies=[require_role("admin")])
async def reindex():
    async with app.state.pool.acquire() as conn, conn.transaction():
        await write_outbox(conn, "idx-1", "reindex_requested", "search-service", {"by": "admin"})
    return {"status": "accepted"}
```

| Pour… | Ouvrir |
|---|---|
| Ajouter un claim obligatoire | `src/watchstore_common/security.py` (et `libs/php/.../JwtVerifier.php`) |
| Changer un champ du log commun | `src/watchstore_common/logs.py` (et `contracts/logs/`) |
| Ajouter une métrique commune | `src/watchstore_common/telemetry.py` |

## 8. Guide de navigation et de maintenance

- Toute modification touche les 6 services Python : lancer `make test` et reconstruire les images (`make build`).
- `security.verifier` est un état global initialisé par `create_app` : un service qui n'utilise pas `create_app` doit
  l'initialiser lui-même, sinon `AssertionError: security.verifier non initialisé`.
- `ResilientClient` garde l'état du disjoncteur en mémoire du processus : avec plusieurs réplicas, chacun a le sien.
- `write_outbox` n'ouvre pas de transaction : l'appeler dans celle de l'écriture métier, sinon l'événement peut partir
  sans la donnée (ou l'inverse).

---
Liens : [README parent (libs/python)](../README.md) · [src/watchstore_common/](src/watchstore_common/README.md)
