#!/bin/sh
# data/databases/minio/init.sh : script du conteneur ponctuel minio-init (image MINIO_MC_IMAGE, socle, data/databases/compose.yaml ;
# monté en lecture seule sur /init.sh), lancé quand minio (Silo) est sain.
# Entrées : MINIO_ROOT_USER, MINIO_ROOT_PASSWORD et MINIO_BUCKETS (liste séparée par des espaces) du .env.
# Effet : crée les buckets listés dans MINIO_BUCKETS (idempotent) ; versionne celui des sauvegardes.
#   watchstore-lake (lake Delta), watchstore-checkpoints (Spark Streaming et lake), watchstore-media (images du catalogue),
#   watchstore-backups (make backup-check, versionné pour retrouver une sauvegarde antérieure).
# Attendu par lake-ingest, spark-streaming et backup (condition service_completed_successfully).
# Silo fournit « mc » ou « mcli » selon la version.
set -eu
MC=$(command -v mc || command -v mcli)
$MC alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
for b in $MINIO_BUCKETS; do $MC mb --ignore-existing "local/$b"; done
$MC version enable local/watchstore-backups 2>/dev/null || true
echo "buckets prêts : $MINIO_BUCKETS"
