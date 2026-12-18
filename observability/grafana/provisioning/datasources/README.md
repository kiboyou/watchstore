# observability/grafana/provisioning/datasources

## 1. Présentation et rôle

Sources de données créées automatiquement au démarrage de Grafana (profil `obs`). Leurs `uid` sont fixes : les
tableaux de `observability/grafana/dashboards/` s'y réfèrent.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  Y["datasources.yml"] --> PR["Prometheus<br/>http://prometheus:9090 (défaut)"]
  Y --> LO["Loki<br/>http://loki:3100"]
  Y --> JA["Jaeger<br/>http://jaeger:16686"]
  Y --> PG["PostgreSQL-analytics<br/>postgres:5432, rôle backup_ro"]
```

## 3. Structure détaillée

```
observability/grafana/provisioning/datasources/
└── datasources.yml
```

| Nom | uid | Type | Cible |
|---|---|---|---|
| Prometheus | `prometheus` | `prometheus` (source par défaut) | `http://prometheus:9090` |
| Loki | `loki` | `loki` | `http://loki:3100` |
| Jaeger | `jaeger` | `jaeger` | `http://jaeger:16686` |
| PostgreSQL-analytics | `pg-analytics` | `grafana-postgresql-datasource` | `postgres:5432`, base `$POSTGRES_DB`, utilisateur `backup_ro`, mot de passe `$BACKUP_DB_PWD`, `sslmode: disable` |

## 4. Fonctionnement technique et fonctionnel

Grafana remplace `$POSTGRES_DB` et `$BACKUP_DB_PWD` par les variables d'environnement du conteneur `grafana`
(déclarées dans `observability/compose.yaml`) : aucun secret dans le dépôt. `backup_ro` est en lecture
seule sur tous les schémas de service (droits posés par `data/databases/postgres/init/00_roles_and_schemas.sh`).

## 5. Flux de données et interactions

Grafana interroge chaque source à l'affichage d'un panneau ; rien n'est écrit.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `POSTGRES_DB` | base interrogée | `watchstore` |
| `BACKUP_DB_PWD` | mot de passe de `backup_ro` | `CHANGE_ME` (remplacé par `make init`) |

`make up-obs` ; après modification : `docker compose restart grafana`.

## 7. Exemples pratiques

```bash
# Tester la source PostgreSQL avec les mêmes identifiants
docker compose exec postgres sh -c 'PGPASSWORD=$BACKUP_DB_PWD psql -h localhost -U backup_ro -d watchstore \
  -c "SELECT count(*) FROM analytics.kpi_windows"'
```

## 8. Guide de navigation et de maintenance

- Nouvelle source : ajouter une entrée avec un `uid` fixe ; la cible doit être un nom de service Compose.
- Pièges : Jaeger et Prometheus n'existent qu'avec le profil `obs` (déjà le cas de Grafana) ; Loki est dans le socle.

---
Parent : [observability/grafana](../../README.md)
