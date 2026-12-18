# observability/ : logs, métriques et traces

## 1. Présentation et rôle

Ce dossier regroupe la configuration de tout ce qui permet de **voir** la plateforme :

- **logs** (socle, toujours démarré) : Fluent Bit reçoit la sortie standard de tous les conteneurs, la normalise,
  masque les données sensibles et l'écrit dans Loki ; les lignes `category=audit` partent aussi dans Kafka ;
- **métriques et traces** (profil `obs`) : Prometheus, Pushgateway, kafka-exporter, Grafana, OpenTelemetry
  Collector et Jaeger.

| Sous-dossier | Contenu | README |
|---|---|---|
| `fluent-bit/` | `fluent-bit.conf`, `parsers.conf`, `normalize.lua` | [fluent-bit/README.md](fluent-bit/README.md) |
| `loki/` | `loki.yml` : stockage et rétention des logs | [loki/README.md](loki/README.md) |
| `prometheus/` | `prometheus.yml` (découverte Docker), `rules.yml` (règles et alertes) | [prometheus/README.md](prometheus/README.md) |
| `grafana/` | `provisioning/` (sources, fournisseur de tableaux), `dashboards/` (2 tableaux JSON) | [grafana/README.md](grafana/README.md) |
| `otel/` | `collector.yml` : traces OTLP vers Jaeger | [otel/README.md](otel/README.md) |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ALL["tous les conteneurs<br/>(stdout)"] -->|"pilote fluentd :24224"| FB["fluent-bit"]
  FB -->|"push HTTP"| LO[("loki")]
  FB -->|"category=audit"| K[["Kafka watchstore.audit.v1"]]
  K --> LOGS["service logs<br/>(journal d'audit)"]
  PR["prometheus"] -->|"scrape /metrics (5 s)"| ALL
  PR --> PGW["pushgateway<br/>(jobs batch)"]
  PR --> KE["kafka-exporter"]
  SVC["services"] -->|"OTLP"| OT["otel-collector"] --> JA["jaeger"]
  GR["grafana"] --> PR & LO
  GR -->|"backup_ro"| AN[("PostgreSQL analytics")]
  DASH["dashboard"] -->|"API Prometheus"| PR
```

## 3. Structure détaillée

```
observability/
├── README.md
├── logging.compose.yaml   fluent-bit, loki (socle)
├── compose.yaml           prometheus, pushgateway, kafka-exporter, grafana, otel-collector, jaeger (profil obs)
├── fluent-bit/  loki/  prometheus/  grafana/  otel/
```

| Conteneur | Fichier | Profil | Port hôte | Montage |
|---|---|---|---|---|
| `fluent-bit` | `logging.compose.yaml` | socle | 24224 (`FLUENT_BIT_PORT`) | `observability/fluent-bit` vers `/fluent-bit/etc:ro` |
| `loki` | `logging.compose.yaml` | socle | aucun | `observability/loki/loki.yml`, volume `lokidata` |
| `prometheus` | `compose.yaml` | `obs` | 9090 (`PROMETHEUS_PORT`) | `observability/prometheus` `:ro`, socket Docker `:ro`, volume `promdata` |
| `pushgateway` | `compose.yaml` | `obs` | aucun | aucun |
| `kafka-exporter` | `compose.yaml` | `obs` | aucun | aucun (utile avec le profil `stream`) |
| `grafana` | `compose.yaml` | `obs` | 3000 (`GRAFANA_PORT`) | `grafana/provisioning`, `grafana/dashboards`, volume `grafanadata` |
| `otel-collector` | `compose.yaml` | `obs` | aucun | `otel/collector.yml` |
| `jaeger` | `compose.yaml` | `obs` | 16686 (`JAEGER_PORT`) | aucun |

## 4. Fonctionnement technique et fonctionnel

- **Pilote de logs** : chaque compose déclare l'ancre `x-logging` (pilote Docker `fluentd`, `fluentd-async: "true"`,
  tag `docker.{{.Name}}`). Un collecteur arrêté ne bloque pas les conteneurs. `fluent-bit` et `loki` ne l'utilisent
  pas : pas de boucle.
- **Format commun** : `contracts/logs/log_record.schema.json`. Les formats que l'on ne contrôle pas (Spark,
  PostgreSQL, Kafka) sont reconnus par les parseurs de `parsers.conf`. `normalize.lua` déduit `service` et `language`
  du nom du conteneur et masque e-mails, jetons et numéros de carte.
- **Découverte des métriques** : un conteneur avec le label `prometheus.scrape=true` (et `prometheus.port`,
  `prometheus.path`) est collecté sans modifier `prometheus.yml`. C'est le cas des services, de Traefik, de Fluent Bit
  et de `spark-streaming` (port 9108).
- **Statut « dégradé »** : sonde muette ou taux d'erreur au-dessus de 1 % sur 5 minutes (`rules.yml`, ADR-015).

## 5. Flux de données et interactions

Logs : stdout du conteneur, Fluent Bit, Loki (rétention `LOKI_RETENTION`). Audit : Fluent Bit, Kafka
`watchstore.audit.v1`, service Logs, table `audit.events` chaînée par hachage (ADR-020). Métriques : Prometheus
toutes les 2 s pour les services (5 s pour le reste), lues par Grafana et par l'API Dashboard (écran Santé, écran Flux). Traces : OTLP vers
`otel-collector:4317`, puis Jaeger.

## 6. Démarrage et exécution

```bash
make up          # fluent-bit et loki (socle)
make up-obs      # + Prometheus, Grafana, traces
```

| Variable | Rôle | Défaut |
|---|---|---|
| `FLUENT_BIT_PORT` | entrée forward utilisée par le démon Docker | `24224` |
| `LOKI_RETENTION` | conservation des logs | `168h` |
| `PROMETHEUS_PORT`, `GRAFANA_PORT`, `JAEGER_PORT` | ports publiés | 9090, 3000, 16686 |
| `OTLP_ENDPOINT` | collecteur de traces | `otel-collector:4317` |

## 7. Exemples pratiques

```bash
curl -s http://localhost:9090/api/v1/targets | python3 -m json.tool | grep '"service"'
docker compose logs fluent-bit loki          # ces deux-là ne passent pas par Fluent Bit
```

Dans Grafana (http://localhost:3000) : Explore, source Loki, `{service="orders"}`.

| Besoin | Fichier |
|---|---|
| Nouvelle alerte | `prometheus/rules.yml` |
| Nouveau tableau | `grafana/dashboards/*.json` |
| Masquer une nouvelle donnée sensible | `fluent-bit/normalize.lua` |
| Changer la rétention | `LOKI_RETENTION` dans `.env` |

## 8. Guide de navigation et de maintenance

- Le pilote `fluentd` exige que `fluent-bit` écoute sur la machine : un port 24224 occupé empêche tous les conteneurs
  de démarrer (changer `FLUENT_BIT_PORT`).
- Le projet `watchstore` est écrit en dur dans `prometheus/prometheus.yml` : changer `COMPOSE_PROJECT_NAME` casse la
  découverte.
- Chaîne des logs en détail : [docs/logging.md](../docs/logging.md).

---
Liens : [README racine](../README.md) · [fluent-bit](fluent-bit/README.md) · [loki](loki/README.md) ·
[prometheus](prometheus/README.md) · [grafana](grafana/README.md) · [otel](otel/README.md)
