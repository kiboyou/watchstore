# data/cron

## 1. Présentation et rôle

Planification des jobs batch : `ofelia.ini`, lu par le conteneur `cron` (image `mcuadros/ofelia:${OFELIA_VERSION}`,
profil `lake`, `data/lakehouse/compose.yaml`). Ofelia ne lance pas de nouveaux conteneurs : chaque job est un
`job-exec`, c'est-à-dire une commande exécutée **dans un conteneur déjà démarré** (`postgres` ou `lake-batch`) par
le socket Docker. Décision : ADR-014.

Heures **locales** (variable `TZ` du `.env`, passée aux conteneurs `cron`, `lake-batch` et `lake-ingest`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  OF["cron (Ofelia)<br/>/etc/ofelia.ini"] -->|"socket Docker : exec"| PG["watchstore-postgres-1<br/>psql -f /sql/cron/*.sql"]
  OF -->|"socket Docker : exec"| LB["watchstore-lake-batch-1<br/>./run-job.sh data/lakehouse/jobs/*.py"]
  LB -->|"Delta S3A"| MI[("MinIO watchstore-lake")]
  LB -->|"lecture backup_ro / backup"| SRC[("PostgreSQL, MongoDB")]
  LB -->|"push succès"| PU["Pushgateway (profil obs)"]
  PU --> PR["Prometheus : alerte BatchJobNotSucceeded"]
```

Montages : `./data/cron/ofelia.ini` → `/etc/ofelia.ini:ro`, `/var/run/docker.sock` en lecture seule.
`depends_on: [lake-batch]`.

## 3. Structure détaillée

```
data/cron/
└── ofelia.ini
```

| Fichier | Rôle |
|---|---|
| `ofelia.ini` | une section `[job-exec "<nom>"]` par job : `schedule` (6 champs, secondes en tête), `container`, `user`, `command` |

## 4. Fonctionnement technique et fonctionnel

| Heure | Job | Conteneur | Action |
|---|---|---|---|
| 00:10 | `pg-partitions` | postgres | partitions mensuelles de `orders` / `order_lines` (mois courant + 3) |
| 00:30 | `extract-reference` | lake-batch | dim_warehouses, dim_products |
| 00:45 / 00:50 / 00:55 / 01:00 | `staging-orders` / `-inventory` / `-payments` / `-shipments` | lake-batch | raw > staging de la veille |
| 01:10 | `curated` | lake-batch | faits et dim_date de la veille |
| 01:40 | `consumption` | lake-batch | remplissage des entrepôts, ventes du jour |
| 03:30 | `maintenance` | lake-batch | OPTIMIZE et VACUUM Delta |
| 04:00 | `catalog-refresh` | lake-batch | `docs/lake/out/catalog.html` |
| 04:30 | `pg-outbox-purge` | postgres | lignes outbox de plus de 7 jours |

- L'enchaînement raw > staging > curated > consumption repose sur les **horaires**, pas sur des dépendances : un job
  en retard n'est pas attendu par le suivant.
- Les jobs du lake traitent « hier » : `$(date -d yesterday +%F)`, évalué dans `lake-batch` (même `TZ`).
- Rien entre 02:00 et 03:00 (changement d'heure : heure sautée en mars, jouée deux fois en octobre).
- `user = spark` ou `postgres` : l'utilisateur du conteneur, comme `make lake-job` (mêmes droits sur `/tmp/.ivy2`).
- Commandes entre guillemets simples, sans `;`, `#` ni guillemet double (format gcfg d'Ofelia) ; le SQL des jobs
  PostgreSQL est donc dans `data/databases/postgres/sql/cron/`.

## 5. Flux de données et interactions

Entrées : horloge, zone raw du lake (alimentée en continu par `lake-ingest`), PostgreSQL et MongoDB (référence).
Sorties : tables Delta staging, curated, consumption dans `s3a://watchstore-lake`, page `docs/lake/out/catalog.html`
(volume monté dans `lake-batch`), partitions et purges PostgreSQL, métrique
`watchstore_batch_last_success_timestamp_seconds` poussée à la Pushgateway (`data/lakehouse/jobs/common.py`).

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `OFELIA_VERSION` | version de l'image | `0.3.13` |
| `TZ` | fuseau des horaires (UTC sans cette variable) | `Europe/Paris` |
| `COMPOSE_PROJECT_NAME` | préfixe des noms de conteneurs écrits en dur | `watchstore` |

```bash
make up-lake          # ou make up-all : démarre lake-ingest, lake-batch et cron
docker compose logs -f cron
```

## 7. Exemples pratiques

```bash
# Lancer un job du lake à la main (même commande qu'Ofelia)
make lake-job j="staging.py orders --date 2026-11-02"
make lake-job j="curated.py --date 2026-11-02"

# Job PostgreSQL à la main
docker compose exec -u postgres postgres bash -c \
  'psql -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB -f /sql/cron/create_partitions.sql'

# Dernier succès de chaque job (profil obs)
curl -s 'http://localhost:9090/api/v1/query?query=watchstore_batch_last_success_timestamp_seconds'
```

## 8. Guide de navigation et de maintenance

- Ajouter un job : une section `[job-exec "<nom>"]` ; le script du lake va dans `data/lakehouse/jobs/`, le SQL dans
  `data/databases/postgres/sql/cron/`. Puis `docker compose restart cron`.
- Suivi : `docker compose logs cron` (sortie de chaque exécution), Loki `{service="cron"}`, alerte Prometheus
  `BatchJobNotSucceeded` (pas de succès depuis 26 h ; profil `obs`, sans Alertmanager).
- Pièges : un conteneur renommé (projet Compose différent, `--scale`) fait échouer le job ; un `;` dans une commande
  la coupe silencieusement ; un `"` disparaît.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
