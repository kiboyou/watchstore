# Outils de sauvegarde pour tools/backup/backup_restore.sh (make backup-check) : conteneur ponctuel.
# Base = image PostgreSQL du projet (pg_dump, pg_restore, psql, createdb de la MÊME version que le serveur),
# plus mongodump (mongodb-tools) et le client MinIO (minio-client, binaire « mcli »), paquets Alpine.
# POSTGRES_VERSION doit donc être une variante -alpine (16-alpine dans .env.example).
# Utilisée par : le service backup (profil backup, tools/compose.yaml, image watchstore/backup:dev).
# Sorties : /backups/<horodatage>/ dans le conteneur, copiées dans le bucket MinIO watchstore-backups.
ARG POSTGRES_VERSION=16-alpine
FROM postgres:${POSTGRES_VERSION}
RUN apk add --no-cache bash mongodb-tools minio-client \
 && ln -s /usr/bin/mcli /usr/local/bin/mc
COPY tools/backup/backup_restore.sh /usr/local/bin/backup_restore.sh
RUN chmod +x /usr/local/bin/backup_restore.sh && mkdir -p /backups
ENTRYPOINT ["/usr/local/bin/backup_restore.sh"]
