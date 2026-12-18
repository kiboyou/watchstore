# data/databases/minio

## 1. Présentation et rôle

Création des buckets (lake, checkpoints, images, sauvegardes) du stockage objet. Le serveur est `minio`, image
`${MINIO_IMAGE}` = `pgsty/silo:latest` (fork compatible de MinIO, qui n'est plus publié sur Docker Hub : mêmes
variables, ports et API S3). Le conteneur ponctuel `minio-init` (image `${MINIO_MC_IMAGE}` = `pgsty/mc:latest`)
exécute `init.sh` puis s'arrête. Les deux sont dans le socle (`data/databases/compose.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MI["minio-init<br/>init.sh"] -->|"mc mb, mc version enable"| S3[("minio (Silo)<br/>:9000 API, :9001 console")]
  S3 --- B1["watchstore-lake"] & B2["watchstore-checkpoints"] & B3["watchstore-media"] & B4["watchstore-backups (versionné)"]
  LK["lake (PySpark)"] -->|S3A| B1
  LK -->|checkpoints streaming| B2
  FL["Spark Structured Streaming"] -->|"checkpoints"| B2
  CA["services/catalog-service"] -->|"URL d'images"| B3
  BK["make backup-check"] --> B4
```

Montage : `./data/databases/minio/init.sh` → `/init.sh:ro` (entrypoint `/bin/sh /init.sh`). `minio-init` attend que `minio`
soit sain ; `lake-ingest`, `spark-streaming` et `backup` attendent que `minio-init` ait réussi.

## 3. Structure détaillée

```
data/databases/minio/
└── init.sh
```

| Fichier | Rôle |
|---|---|
| `init.sh` | alias `local` vers `http://minio:9000`, `mc mb --ignore-existing` pour chaque bucket, versionnage de `watchstore-backups` |

## 4. Fonctionnement technique et fonctionnel

| Bucket | Utilisé par | Contenu |
|---|---|---|
| `watchstore-lake` | `data/lakehouse/jobs/*` (`s3a://watchstore-lake`) | tables Delta raw, staging, curated, consumption, quarantaine |
| `watchstore-checkpoints` | Spark Structured Streaming (`s3a://watchstore-checkpoints/spark-streaming`), lake (`/lake`) | état de reprise |
| `watchstore-media` | `services/catalog-service` (`MediaUrls.php`) | images des produits (`products/<id>/...`) |
| `watchstore-backups` | `tools/backup/backup_restore.sh` | dumps PostgreSQL et MongoDB horodatés, versionnés |

`init.sh` est idempotent (`--ignore-existing`). Silo fournit `mc` ou `mcli` selon la version : le script prend
celui qui existe. L'échec du versionnage est ignoré (`|| true`).

## 5. Flux de données et interactions

Entrées : `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `MINIO_BUCKETS`. Sortie : buckets créés, ligne
`buckets prêts : ...` dans `docker compose logs minio-init`.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `MINIO_IMAGE` / `MINIO_MC_IMAGE` | images serveur et client | `pgsty/silo:latest` / `pgsty/mc:latest` |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | compte administrateur (aussi utilisé par le lake et Spark Structured Streaming) | `watchstore` / `CHANGE_ME` |
| `MINIO_BUCKETS` | buckets à créer | `"watchstore-lake watchstore-checkpoints watchstore-media watchstore-backups"` |
| `MINIO_API_PORT` / `MINIO_CONSOLE_PORT` | ports hôte | `9000` / `9001` |

```bash
make up                                # crée les buckets
docker compose up minio-init           # rejouer après ajout d'un bucket
```

## 7. Exemples pratiques

```bash
docker compose run --rm --entrypoint sh minio-init -c \
  'mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls local'
# [..] watchstore-backups/  watchstore-checkpoints/  watchstore-lake/  watchstore-media/
```

Console : http://localhost:9001 (identifiants `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`).

## 8. Guide de navigation et de maintenance

- Nouveau bucket : l'ajouter à `MINIO_BUCKETS` dans `.env.example` et `.env`, puis `docker compose up minio-init`.
- Pièges : sur une image où seul `mcli` existe, la commande d'exemple ci-dessus doit utiliser `mcli`. Les données
  sont dans le volume `miniodata` (effacé par `make reset`).
- Logs : `docker compose logs minio minio-init`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
