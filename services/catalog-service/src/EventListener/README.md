# services/catalog-service/src/EventListener : écouteurs du noyau Symfony

## 1. Présentation et rôle

Écouteurs des événements du noyau HTTP de Symfony, enregistrés automatiquement (autoconfiguration) :

- `TelemetrySubscriber` : un span OpenTelemetry SERVER et deux métriques Prometheus par requête
  (équivalent PHP de `FastAPIInstrumentor` + `prometheus-fastapi-instrumentator` côté Python) ;
- `AccessDeniedListener` : convertit une `AccessDenied` non interceptée en réponse 401/403 au format
  d'erreur commun `{code, message, trace_id}`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  K["HttpKernel<br/>request, exception, response, terminate"] --> TS["TelemetrySubscriber"]
  K -->|"exception"| AD["AccessDeniedListener"]
  TS -->|"TracerProvider"| TR["Infra/Tracing → OTLP/HTTP otel-collector:4318 → Jaeger"]
  TS -->|"observe()"| HM["Infra/HttpMetrics → Redis"]
  TS -->|"warning"| LOG["Monolog → stdout → Fluent Bit"]
  TS -.->|"Globals : spans CLIENT"| RC["ResilientClient (libs/php)"]
```

## 3. Structure détaillée

```
EventListener/
├── AccessDeniedListener.php
└── TelemetrySubscriber.php
```

| Fichier | Rôle |
|---|---|
| `TelemetrySubscriber.php` | Abonné à `kernel.request` (priorité 4096), `kernel.exception` (4096), `kernel.response` (−4096), `kernel.terminate` (−4096). Ouvre, nomme et termine le span ; écrit les métriques après l'envoi de la réponse. |
| `AccessDeniedListener.php` | `#[AsEventListener]` sur `kernel.exception` : `AccessDenied` → `JsonResponse` `UNAUTHENTICATED` (401) ou `FORBIDDEN` (403) avec le `trace_id` du span courant. |

## 4. Fonctionnement technique et fonctionnel

1. **request** : reprise du `traceparent`/`tracestate` entrant (W3C), span SERVER `POST` rendu actif ;
   le `TracerProvider` du SDK est aussi publié dans `Globals` pour que `ResilientClient` crée des spans
   CLIENT et propage `traceparent` vers Inventory et Orders.
2. **exception** : l'exception est attachée au span.
3. **response** : code HTTP définitif, nom du span `POST /v1/catalog/graphql` (gabarit de route via
   `HttpMetrics::handlerLabel`), statut ERROR si ≥ 500, fin du span.
4. **terminate** (après l'envoi au client) : `forceFlush()` des spans, puis
   `http_requests_total` et `http_request_duration_seconds` dans Redis. Un échec est journalisé
   (`trace_export_failed`, `metrics_write_failed`) sans effet sur la réponse déjà envoyée.

`/healthz` et `/metrics` sont exclus (sondes et collecte toutes les 2 s).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant C as Client
  participant TS as TelemetrySubscriber
  participant APP as Contrôleur
  participant R as Redis
  participant O as otel-collector
  C->>TS: requête (traceparent)
  TS->>TS: span SERVER actif
  TS->>APP: traitement
  APP-->>TS: réponse (kernel.response)
  TS->>TS: nom, code, fin du span
  TS-->>C: réponse envoyée
  TS->>O: export OTLP/HTTP (kernel.terminate)
  TS->>R: métriques
```

## 6. Démarrage et exécution

Actifs dès le démarrage du service. Variables utiles :

| Variable | Rôle | Défaut |
|---|---|---|
| `OTLP_ENDPOINT` | collecteur (converti en `http://otel-collector:4318/v1/traces`) | `otel-collector:4317` |
| `OTEL_SDK_DISABLED` | `true` : aucun export | `false` |
| `REDIS_HOST` | stockage des métriques | `redis` |

Sans le profil `obs`, l'export vers le collecteur échoue (délai de 2 s au plus, après l'envoi de la réponse) ;
les `trace_id` restent présents dans les logs.

## 7. Exemples pratiques

```bash
# Requête avec une trace imposée, puis recherche dans Jaeger (http://localhost:16686, service catalog)
curl -s -X POST http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" \
  -H 'traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01' \
  -H 'Content-Type: application/json' -d '{"query":"{ brands }"}'
make logs s=catalog | grep 4bf92f3577b34da6a3ce929d0e0e4736
```

Requête PromQL (Prometheus, profil `obs`) :
`sum by (status) (rate(http_requests_total{service="catalog"}[5m]))`.

| Pour… | Ouvrir |
|---|---|
| changer ce qui est exclu des métriques | `TelemetrySubscriber::UNTRACKED` |
| ajouter un attribut au span | `TelemetrySubscriber::onRequest` / `onResponse` |

## 8. Guide de navigation et de maintenance

- Les priorités 4096 / −4096 sont volontaires : le span couvre le routeur et tous les autres écouteurs,
  et le code HTTP lu est le code final.
- Ne pas écrire le label `service` dans les métriques : Prometheus l'ajoute (sinon `exported_service`).
- Piège : un warning `metrics_write_failed` signale en général Redis indisponible ; `trace_export_failed`,
  un collecteur absent (profil `obs` non lancé).

Liens : [README parent](../README.md) · [README du service](../../README.md)
