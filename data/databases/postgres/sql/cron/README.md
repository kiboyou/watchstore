# data/databases/postgres/sql/cron

## 1. Présentation et rôle

SQL des deux jobs nocturnes de maintenance PostgreSQL, lancés par le conteneur `cron` (Ofelia, profil `lake`) dans
le conteneur `postgres`. Ils ne font qu'appeler les fonctions définies par
[`../10_maintenance.sql`](../README.md). Ce dossier est monté avec `sql/` sur `/sql/cron`, mais **n'est pas
exécuté à l'initialisation** (le script d'init ne lance que `/sql/[0-9]*.sql`).

Le SQL est dans des fichiers parce qu'Ofelia (format gcfg) interdit `;`, `#` et `"` dans une commande
(voir [data/cron](../../../../cron/README.md)).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  OF["cron (Ofelia)<br/>data/cron/ofelia.ini"] -->|"job-exec dans watchstore-postgres-1<br/>psql -f /sql/cron/*.sql"| PG[("postgres")]
  PG --> F1["orders.create_future_partitions(3)"]
  PG --> F2["orders / inventory / payments .purge_outbox()"]
  F2 -.vérifie.-> SL["slot watchstore_outbox_slot (Debezium)"]
```

## 3. Structure détaillée

```
data/databases/postgres/sql/cron/
├── create_partitions.sql
└── purge_outbox.sql
```

| Fichier | Job Ofelia | Heure | Rôle |
|---|---|---|---|
| `create_partitions.sql` | `pg-partitions` | 00:10 | `SELECT * FROM orders.create_future_partitions(3)` : partitions de `orders` et `order_lines` du mois courant à +3 mois |
| `purge_outbox.sql` | `pg-outbox-purge` | 04:30 | `orders.purge_outbox()`, `inventory.purge_outbox()`, `payments.purge_outbox()` : lignes de plus de 7 jours |

## 4. Fonctionnement technique et fonctionnel

- `create_future_partitions` renvoie une ligne par partition (`partition_name`, `result` : `créée`, `existe déjà`
  ou `bloquée par la partition DEFAULT`). Idempotent.
- `purge_outbox` renvoie le nombre de lignes supprimées ; 0 (avec un `NOTICE`) tant que le slot Debezium n'existe
  pas, pour que le premier démarrage du connecteur publie toutes les lignes existantes.
- Exécutés en `postgres` (superutilisateur) : `EXECUTE` sur ces fonctions est retiré à `PUBLIC`.

## 5. Flux de données et interactions

Entrée : horloge d'Ofelia (`TZ` du `.env`). Sortie : partitions créées, lignes outbox supprimées, résultat affiché
dans les logs du conteneur `cron`.

## 6. Démarrage et exécution

Automatique avec `make up-lake` / `make up-all` (le conteneur `cron` est dans le profil `lake`). Sans ce profil,
aucune maintenance ne tourne : les 3 mois de partitions d'avance créés à l'init, puis la partition `DEFAULT`, servent
de marge.

## 7. Exemples pratiques

```bash
# Lancer un job à la main, comme Ofelia
docker compose exec -u postgres postgres bash -c \
  'psql -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB -f /sql/cron/create_partitions.sql'
#  partition_name    |   result
#  orders_2026_11    | existe déjà
#  ...
docker compose exec -u postgres postgres bash -c \
  'psql -v ON_ERROR_STOP=1 -U $POSTGRES_USER -d $POSTGRES_DB -f /sql/cron/purge_outbox.sql'
```

## 8. Guide de navigation et de maintenance

- Nouveau job SQL : un fichier ici + une section `[job-exec]` dans `data/cron/ofelia.ini`.
- Changer la profondeur ou la rétention : l'argument passé ici (`3`, ou `'14 days'` à `purge_outbox`).
- Suivi : `docker compose logs cron` ; un `WARNING ... partition non créée` signale des lignes dans la partition
  `DEFAULT` à traiter à la main.

---
Parent : [data/databases/postgres/sql](../README.md)
