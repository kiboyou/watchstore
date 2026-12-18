# services/catalog-service/src/Infra : briques techniques du catalogue

## 1. Présentation et rôle

Infrastructure propre au service catalog, sans règle métier :

- `ServiceToken` : jeton du compte technique `svc-catalog` pour appeler Inventory et Orders ;
- `Tracing` : fabrique du `TracerProvider` OpenTelemetry (export OTLP/HTTP vers le collecteur, puis Jaeger) ;
- `HttpMetrics` : métriques HTTP Prometheus stockées dans Redis.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  GC["Controller/GraphQLController"] -.->|"get() à la demande"| ST["ServiceToken"]
  ST -->|"GET/SETEX svc-token:catalog"| R[("Redis")]
  ST -->|"POST /v1/auth/token"| AUTH["auth :8000"]
  CFG["config/services.yaml (factory)"] --> TR["Tracing"]
  TR -->|"OTLP/HTTP :4318 /v1/traces"| OTEL["otel-collector → Jaeger"]
  TS["EventListener/TelemetrySubscriber"] -->|"observe()"| HM["HttpMetrics"]
  HM -->|"promphp"| R
  OC["Controller/OpsController /metrics"] -->|"lecture"| R
  PROM["Prometheus"] --> OC
```

## 3. Structure détaillée

```
Infra/
├── HttpMetrics.php
├── ServiceToken.php
└── Tracing.php
```

| Fichier | Rôle |
|---|---|
| `ServiceToken.php` | Lit `svc-token:catalog` dans Redis ; sinon `POST AUTH_URL/v1/auth/token` `{client_id: "svc-catalog", api_key}` (timeout 3 s) et met en cache `expires_in − 60` s. |
| `Tracing.php` | `createTracerProvider()` : ressource `service.name`, `service.namespace=watchstore`, `telemetry.sdk.language=php` ; `BatchSpanProcessor` + exportateur OTLP/HTTP (timeout 2 s) si une destination existe et que `OTEL_SDK_DISABLED` ≠ `true`. `tracesEndpoint()` : `otel-collector:4317` → `http://otel-collector:4318/v1/traces`. |
| `HttpMetrics.php` | `observe()` : `http_requests_total{method, handler, status}` et `http_request_duration_seconds{method, handler}` (seaux 5 ms à 10 s). `handlerLabel()` : gabarit de route, `none` hors route. Registre chargé à la demande (Redis contacté seulement à l'écriture). |

## 4. Fonctionnement technique et fonctionnel

- **Pourquoi Redis** : FrankenPHP en mode classique ne garde rien entre deux requêtes ; jeton et compteurs
  doivent survivre à la requête.
- **Pourquoi OTLP/HTTP** : les services Python parlent gRPC (4317) ; en PHP, gRPC exige une extension.
  La même variable `OTLP_ENDPOINT` est réutilisée et le port est converti (un autre port est conservé).
- **Mêmes métriques que Python** : noms et labels identiques, pour que la règle `service:error_ratio:5m`
  (`observability/prometheus/rules.yml`) et les tableaux Grafana couvrent aussi le catalogue. Le label `service`
  est ajouté par Prometheus.
- Le jeton `svc-catalog` porte le rôle `service_account` et les scopes `inventory:init`, `orders:exists`
  (`services/auth-service/app/seed.py`).

## 5. Flux de données et interactions

1. Un résolveur qui doit appeler Inventory ou Orders appelle `service_headers` du contexte →
   `ServiceToken::get()` → Redis (succès) ou Auth puis Redis (une fois au plus par requête).
2. Le jeton part dans l'en-tête `Authorization` des appels `ResilientClient` vers Inventory et Orders ;
   un échec (Auth ou Redis injoignable) devient l'erreur GraphQL `DEPENDENCY_UNAVAILABLE`.
3. Fin de requête → `HttpMetrics::observe()` → Redis ; Prometheus lit `/metrics` toutes les 2 s.
4. Spans → `BatchSpanProcessor` → `forceFlush()` en fin de requête → collecteur → Jaeger.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `AUTH_URL` | adresse d'Auth | `http://auth:8000` |
| `SVC_CATALOG_API_KEY` | clé du compte `svc-catalog` | `.env` (`CHANGE_ME` dans `.env.example`) |
| `REDIS_HOST` | cache et métriques | `redis` |
| `SERVICE_NAME` | `service.name` des traces | `catalog` |
| `OTLP_ENDPOINT` | collecteur | `otel-collector:4317` |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | URL complète, prioritaire | vide |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` ou `http/json` | `http/protobuf` |
| `OTEL_SDK_DISABLED` | désactive l'export | `false` |

Tests : `vendor/bin/phpunit tests` (`TelemetryTest` couvre `tracesEndpoint` et `handlerLabel`).

## 7. Exemples pratiques

```bash
# Jeton en cache et durée restante
docker compose exec redis redis-cli TTL svc-token:catalog        # ex. 812
# Forcer un nouveau jeton (après rotation de SVC_CATALOG_API_KEY)
docker compose exec redis redis-cli DEL svc-token:catalog
# Taux d'erreurs 5xx du catalogue (Prometheus)
#   service:error_ratio:5m{service="catalog"}
```

| Pour… | Ouvrir |
|---|---|
| changer la marge de renouvellement du jeton | `ServiceToken.php` (`expires_in - 60`) |
| exporter en JSON plutôt qu'en protobuf | variable `OTEL_EXPORTER_OTLP_PROTOCOL=http/json` |
| changer les seaux de latence | `HttpMetrics::BUCKETS` |

## 8. Guide de navigation et de maintenance

- Si Redis requiert un mot de passe un jour, la connexion se règle dans `config/services.yaml` (service `Redis`).
- Une clé `SVC_CATALOG_API_KEY` erronée fait échouer en `DEPENDENCY_UNAVAILABLE` les champs qui appellent
  Inventory ou Orders (`stock`, `totalAvailable`, `createProduct`, `deleteProduct`) ; voir `make logs s=auth`
  (`service_token_refused`).
- Piège : écrire le label `service` dans `HttpMetrics` le ferait renommer `exported_service` par Prometheus.
- `Tracing` exporte les traces du catalogue en OTLP/HTTP vers le collecteur (Jaeger, service `catalog`).

Liens : [README parent](../README.md) · [README du service](../../README.md)
