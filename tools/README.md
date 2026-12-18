# tools/ : outils de démonstration, de panne et de sauvegarde

## 1. Présentation et rôle

Outils qui ne font pas partie de l'application mais servent à la **prouver** : générer du trafic réaliste,
provoquer des pannes volontaires, sauvegarder et restaurer les bases. La validation des contrats est dans [`ci/`](../ci/README.md), à la racine.
Aucun service métier n'importe ce code. Les outils passent par les **vraies** interfaces : API via Traefik,
Kafka, PostgreSQL, `docker compose`.

| Sous-dossier | Contenu | Lancé par |
|---|---|---|
| [`traffic-generator/`](traffic-generator/README.md) | Générateur de sessions et de commandes, comptage exactly-once | `make demo`, `demo-rupture`, `demo-refus`, `check-counts` |
| [`chaos/`](chaos/README.md) | Arrêt d'un service, `SIGKILL` du driver Spark Structured Streaming | `make chaos-stock`, `make chaos-spark` |
| [`backup/`](backup/README.md) | Sauvegarde PostgreSQL + MongoDB vers MinIO, restauration vérifiée | `make backup-check` |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["Makefile"] --> TG["traffic-generator<br/>(conteneur, profil demo)"]
  MK --> CH["chaos/*.sh<br/>(sur la machine)"]
  MK --> BK["backup<br/>(conteneur, profil backup)"]
  TG -->|"HTTP via Traefik :8080"| API["auth, orders, catalog"]
  TG -->|"Kafka clickstream.v1"| K[["Kafka"]]
  TG -->|"SQL lecture"| PG[("PostgreSQL")]
  CH -->|"docker compose stop/kill"| C["inventory, spark-streaming"]
  BK -->|"pg_dump / mongodump"| PG
  BK --> MG[("MongoDB")]
  BK -->|"S3"| MI[("MinIO watchstore-backups")]
```

## 3. Structure détaillée

```
tools/
├── README.md
├── compose.yaml          seed-auth, seed-catalog (socle), traffic-generator (demo), backup (backup)
├── backup/
│   ├── Dockerfile
│   └── backup_restore.sh
├── chaos/
│   ├── kill_spark_streaming.sh
│   └── stop_service.sh
└── traffic-generator/
    ├── Dockerfile
    ├── generate.py
    ├── customers.py
    └── compare_counts.py
```

| Fichier | Rôle |
|---|---|
| `compose.yaml` | Conteneurs des outils, inclus par `docker-compose.yml` |
| `backup/Dockerfile` | Image `watchstore/backup:dev` (voir [backup/README.md](backup/README.md), section 9) |
| `backup/backup_restore.sh` | Point d'entrée de l'image `watchstore/backup:dev` |
| `chaos/stop_service.sh` | Arrête un service N secondes (disjoncteur de Orders) |
| `chaos/kill_spark_streaming.sh` | Arrêt brutal puis relance du driver Spark Structured Streaming |
| `traffic-generator/Dockerfile` | Image `watchstore/traffic-generator:dev` (contexte = ce dossier) |
| `traffic-generator/generate.py` | Point d'entrée par défaut du générateur |
| `traffic-generator/customers.py` | 160 clients fictifs déterministes |
| `traffic-generator/compare_counts.py` | Comparaison Kafka / Spark Structured Streaming après panne |

Un dossier `traffic-generator/__pycache__/` peut apparaître localement : il est ignoré par git.

## 4. Fonctionnement technique et fonctionnel

- **Démonstrations de soutenance** : chaque outil correspond à une preuve demandée (tableau « Démonstrations de
  soutenance » du README racine) : rupture en direct, compensation Saga, circuit breaker, reprise sans perte,
  sauvegarde restaurée.
- Les outils exécutés en conteneur (générateur, sauvegarde) reçoivent leurs variables de `tools/compose.yaml` ;
  les scripts de panne tournent sur la machine et pilotent Docker Compose.
- Détails dans chaque README de sous-dossier.

## 5. Flux de données et interactions

Le générateur alimente toute la chaîne (API → outbox → Debezium → Kafka → Spark Structured Streaming → `analytics` → Dashboard → front) ;
les scripts de panne la perturbent ; `compare_counts.py` vérifie qu'aucun événement n'a été perdu ni compté deux
fois ; la sauvegarde lit les bases et écrit dans MinIO.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `SVC_WEB_API_KEY` | Clé du compte technique `svc-web` (générateur, e2e) | `CHANGE_ME` |
| `BACKUP_DB_PWD` | Mot de passe du rôle `backup_ro` (sauvegarde, lecture du générateur) | `CHANGE_ME` |
| `MONGO_BACKUP_PWD` | Utilisateur MongoDB `backup` | `CHANGE_ME` |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | Accès MinIO (sauvegarde) | `watchstore` / `CHANGE_ME` |

```bash
make up-stream     # prérequis des démos et de chaos-spark
make demo          # Ctrl+C pour arrêter
make chaos-stock ; make chaos-spark ; make check-counts
make backup-check
```

## 7. Exemples pratiques

| Je veux… | Commande | Résultat attendu |
|---|---|---|
| Voir des KPI et alertes | `make demo` | lignes `201 WS-2026-...` (ou `402`, `409`) dans la console |
| Déclencher une rupture | `make demo-rupture` | alerte `low_stock` sur WS-000001 dans la Vue d'ensemble |
| Montrer la compensation | `make demo-refus` | `402`, stock inchangé |
| Ouvrir le disjoncteur | `make chaos-stock` | `503` sur les commandes, `circuit_breaker_state=2` |
| Prouver l'exactly-once | `make chaos-spark` puis `make check-counts` | `Écart : 0` |
| Prouver la sauvegarde | `make backup-check` | `OK orders.orders : n lignes` ... `restaurée et vérifiée` |

## 8. Guide de navigation et de maintenance

- Nouveau scénario de démo : option dans `traffic-generator/generate.py` + cible dans le `Makefile`.
- Nouvelle panne : script dans `chaos/` + cible `chaos-*` dans le `Makefile`.
- Logs : `docker compose logs traffic-generator`, sortie directe des `make ...` (conteneurs `--rm`).
- Les cibles `demo*` et `check-counts` activent les profils `stream` et `demo` (le générateur dépend de `kafka`).

---
Liens : [README racine](../README.md) · [backup/](backup/README.md) · [chaos/](chaos/README.md) · [traffic-generator/](traffic-generator/README.md) · [ci/](../ci/README.md)
