# observability/grafana/dashboards

## 1. Présentation et rôle

Tableaux de bord Grafana au format JSON (exportés depuis Grafana puis commités), chargés automatiquement dans le
dossier « WatchStore » par [`../provisioning/dashboards/dashboards.yml`](../provisioning/dashboards/README.md).
Monté sur `/var/lib/grafana/dashboards:ro`. Les fichiers JSON ne peuvent pas porter de commentaire : ils sont
décrits ici.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PROV["dashboards.yml (provider file)"] -->|charge *.json| D["sante-des-services.json<br/>indicateurs-par-role.json"]
  D -->|"uid prometheus"| PR["Prometheus"]
  D -->|"uid loki"| LO["Loki"]
  D -->|"uid pg-analytics"| PG[("analytics")]
```

## 3. Structure détaillée

```
observability/grafana/dashboards/
├── indicateurs-par-role.json
└── sante-des-services.json
```

| Fichier | Titre / uid | Rafraîchissement, période | Contenu |
|---|---|---|---|
| `sante-des-services.json` | « WatchStore · Santé des services » / `watchstore-health` | 10 s, 30 dernières minutes | statut par service (`up{job="watchstore"}`), requêtes par seconde (`http_requests_total`), latence p95 (`http_request_duration_seconds_bucket`), erreurs récentes (Loki, `level=~"error\|critical"`) |
| `indicateurs-par-role.json` | « WatchStore · Indicateurs par rôle » / `watchstore-roles` | 10 s, dernière heure | une rangée par rôle du sujet (voir ci-dessous) |

Rangées de « Indicateurs par rôle » :

| Rangée | Panneaux | Source |
|---|---|---|
| admin (exploitation) | statut par service, lag Kafka par groupe (`kafka_consumergroup_lag`), taux 5xx (`service:error_ratio:5m`), état des circuit breakers (`circuit_breaker_state` : 0 fermé, 1 demi-ouvert, 2 ouvert) | Prometheus |
| service_account (paiement, antifraude) | durée du dernier micro-lot Spark Streaming, checkpoint compris (`watchstore_streaming_batch_duration_seconds`) ; échecs de paiement par minute (`analytics.kpi_windows`, `metric = 'payment_failures'`) | Prometheus, PostgreSQL |
| logistics (entrepôts) | remplissage par entrepôt (`analytics.warehouse_fill`, dernière fenêtre) ; alertes de rupture et de saturation (`analytics.alerts`) | PostgreSQL |
| analyst (BI) | fraîcheur des KPI (secondes depuis `max(computed_at)`) ; latence p95 de l'API Dashboard | PostgreSQL, Prometheus |
| catalog_manager | requêtes et latence p95 du Catalogue vues par Traefik (`traefik_service_*`) | Prometheus |
| Plateforme : logs et sécurité | lignes de log par niveau ; refus 401/403 (`category="audit"`, `access_denied\|login_failed`) | Loki |

## 4. Fonctionnement technique et fonctionnel

Les panneaux citent leurs sources par uid (`prometheus`, `loki`, `pg-analytics`), définis dans
`provisioning/datasources/datasources.yml`. Les requêtes SQL utilisent `$__timeFilter` et lisent le schéma
`analytics` avec le rôle `backup_ro`.

## 5. Flux de données et interactions

Métriques (services, Traefik, spark-streaming, kafka-exporter) → Prometheus → panneaux ; KPI Spark → `analytics` → panneaux
SQL ; logs → Fluent Bit → Loki → panneaux de logs.

## 6. Démarrage et exécution

Profil `obs` (`make up-obs`), puis http://localhost:3000 > Dashboards > WatchStore. Les panneaux `analytics`
supposent aussi le profil `stream` (Spark Structured Streaming) et du trafic (`make demo`).

## 7. Exemples pratiques

```bash
# Vérifier qu'un JSON est valide avant de le commiter
python3 -m json.tool observability/grafana/dashboards/sante-des-services.json >/dev/null && echo ok
# Requête du panneau « Statut par service » directement dans Prometheus
curl -s 'http://localhost:9090/api/v1/query?query=up{job="watchstore"}'
```

## 8. Guide de navigation et de maintenance

- Modifier un tableau : dans Grafana (modifiable grâce à `allowUiUpdates`), puis Export > JSON et remplacer le
  fichier ici ; garder le même `uid` pour ne pas créer de doublon.
- Les JSON commités n'ont pas de champ `id` (seulement `uid`) : le retirer de l'export, Grafana en attribue un.
- Pièges : une source citée par un autre uid que ceux provisionnés affiche « datasource not found ».

---
Parent : [observability/grafana](../README.md)
