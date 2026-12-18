# observability/grafana

## 1. Présentation et rôle

Provisioning de Grafana (sources de données, fournisseur de tableaux) et tableaux de bord exportés en JSON.
Grafana (image `grafana/grafana:${GRAFANA_VERSION}` = 11.2.2, profil `obs`, `observability/compose.yaml`)
démarre avec tout déjà configuré : aucune action manuelle dans l'interface.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph G["conteneur grafana :3000"]
    P["/etc/grafana/provisioning<br/>(observability/grafana/provisioning)"]
    D["/var/lib/grafana/dashboards<br/>(observability/grafana/dashboards)"]
  end
  G -->|PromQL| PR["prometheus:9090"]
  G -->|LogQL| LO["loki:3100"]
  G -->|traces| JA["jaeger:16686"]
  G -->|"SQL, rôle backup_ro"| PG[("postgres : analytics")]
  U["Navigateur"] -->|"http://localhost:3000"| G
```

Montages : `./observability/grafana/provisioning` → `/etc/grafana/provisioning:ro`, `./observability/grafana/dashboards` →
`/var/lib/grafana/dashboards:ro`, volume `grafanadata` → `/var/lib/grafana`.

## 3. Structure détaillée

```
observability/grafana/
├── dashboards/
│   ├── indicateurs-par-role.json
│   └── sante-des-services.json
└── provisioning/
    ├── dashboards/dashboards.yml
    └── datasources/datasources.yml
```

| Chemin | Rôle |
|---|---|
| [dashboards/](dashboards/README.md) | deux tableaux JSON (« Santé des services », « Indicateurs par rôle ») |
| [provisioning/dashboards/](provisioning/dashboards/README.md) | `dashboards.yml` : charge les JSON dans le dossier « WatchStore » |
| [provisioning/datasources/](provisioning/datasources/README.md) | `datasources.yml` : Prometheus (défaut), Loki, Jaeger, PostgreSQL-analytics |

## 4. Fonctionnement technique et fonctionnel

Au démarrage, Grafana lit tous les `*.yml` de `provisioning/` : il crée les 4 sources de données (uid fixes
`prometheus`, `loki`, `jaeger`, `pg-analytics`) puis charge chaque JSON de `/var/lib/grafana/dashboards`. Les
tableaux référencent les sources par uid, ce qui rend les JSON portables. Les alertes Prometheus
(`observability/prometheus/rules.yml`) sont visibles dans Alerting > Alert rules (règles de la source Prometheus).

## 5. Flux de données et interactions

Entrées : Prometheus (métriques des services, Traefik, Spark Structured Streaming, Fluent Bit, kafka-exporter), Loki (logs normalisés),
PostgreSQL `analytics` (KPI, alertes, remplissage écrits par Spark Structured Streaming), Jaeger (traces). Sortie : affichage seulement.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `GRAFANA_VERSION` | version | `11.2.2` |
| `GRAFANA_PORT` | port hôte | `3000` |
| `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` | compte administrateur | `admin` / `CHANGE_ME` |
| `BACKUP_DB_PWD`, `POSTGRES_DB` | utilisés par la source PostgreSQL-analytics | voir `.env` |

```bash
make up-obs        # puis http://localhost:3000
```

## 7. Exemples pratiques

```bash
# Sources de données provisionnées (API Grafana)
curl -s -u admin:"$GRAFANA_ADMIN_PASSWORD" http://localhost:3000/api/datasources | python3 -m json.tool | grep '"uid"'
# Tableaux du dossier WatchStore
curl -s -u admin:"$GRAFANA_ADMIN_PASSWORD" 'http://localhost:3000/api/search?query=WatchStore'
```

## 8. Guide de navigation et de maintenance

- Nouveau tableau : le construire dans l'interface, l'exporter (Share > Export > JSON), le déposer dans
  `dashboards/`, puis `docker compose restart grafana`.
- Nouvelle source : `provisioning/datasources/datasources.yml` (uid fixe).
- Pièges : une modification faite dans l'interface n'est jamais réécrite dans le dépôt ; « Panel data error » sur
  les panneaux PostgreSQL = profil `stream` absent (tables `analytics` vides) ou `BACKUP_DB_PWD` différent de celui
  de l'init de la base.
- Logs : `docker compose logs grafana`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md) · Sous-dossiers : [dashboards](dashboards/README.md) ·
[provisioning/dashboards](provisioning/dashboards/README.md) · [provisioning/datasources](provisioning/datasources/README.md)
