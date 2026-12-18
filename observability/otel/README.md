# observability/otel

## 1. Présentation et rôle

Configuration du collecteur OpenTelemetry (conteneur `otel-collector`, image
`otel/opentelemetry-collector-contrib:${OTEL_COLLECTOR_VERSION}` = 0.111.0, profil `obs`,
`observability/compose.yaml`). Il reçoit les traces des services et de Traefik et les transmet à Jaeger.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PY["services Python<br/>(FastAPI, httpx, asyncpg)"] -->|"OTLP gRPC :4317"| OC["otel-collector"]
  TR["Traefik"] -->|"OTLP gRPC :4317"| OC
  OC -->|"OTLP gRPC jaeger:4317"| JA["jaeger<br/>http://localhost:16686"]
```

Montage : `./observability/otel/collector.yml` → `/etc/otel/collector.yml:ro`, commande
`--config=/etc/otel/collector.yml`. Aucun port publié.

## 3. Structure détaillée

```
observability/otel/
└── collector.yml
```

| Fichier | Rôle |
|---|---|
| `collector.yml` | récepteur `otlp` (gRPC 4317, HTTP 4318), processeur `batch`, exportateur `otlp/jaeger`, pipeline `traces` |

## 4. Fonctionnement technique et fonctionnel

Un seul pipeline (`traces`) : réception OTLP, regroupement par lots, export OTLP vers Jaeger sans TLS (réseau
interne). Les métriques passent par Prometheus et les logs par Fluent Bit : ils ne transitent pas ici. Le
`trace_id` relie les trois : il est dans chaque ligne de log et dans chaque enveloppe d'événement. Le catalogue PHP
n'embarque que l'API OpenTelemetry, sans exportateur : il n'envoie pas de traces.

## 5. Flux de données et interactions

Entrée : `OTLP_ENDPOINT=otel-collector:4317` (`.env`) dans les services ; `tracing.otlp` dans
`gateway/traefik/traefik.yml`. Sortie : traces consultables dans Jaeger et, via la source Jaeger, dans Grafana.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `OTEL_COLLECTOR_VERSION` | version | `0.111.0` |
| `OTLP_ENDPOINT` | adresse donnée aux services | `otel-collector:4317` |
| `JAEGER_PORT` | interface Jaeger | `16686` |

```bash
make up-obs        # sans ce profil, les services n'envoient leurs traces nulle part (sans erreur bloquante)
```

## 7. Exemples pratiques

```bash
# Une requête, puis sa trace dans Jaeger (service « orders »)
curl -s http://localhost:8080/v1/orders -H "Authorization: Bearer $TOKEN" >/dev/null
# http://localhost:16686 > Search > Service = orders
# Toutes les lignes de log de cette requête : GET /v1/logs/trace/<trace_id> (service Logs, rôle admin)
```

## 8. Guide de navigation et de maintenance

- Ajouter un exportateur (autre backend) : une entrée sous `exporters` et dans `service.pipelines.traces.exporters`.
- Échantillonnage, filtrage : processeurs à ajouter dans `processors` (l'image contrib les fournit).
- Logs : `docker compose logs otel-collector`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
