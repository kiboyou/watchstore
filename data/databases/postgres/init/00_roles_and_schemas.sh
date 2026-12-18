#!/usr/bin/env bash
# data/databases/postgres/init/00_roles_and_schemas.sh : seul script de /docker-entrypoint-initdb.d (data/databases/postgres/init
# monté en lecture seule, data/databases/compose.yaml ; data/databases/postgres/sql est monté sur /sql).
# Entrées : PG_SERVICE_SCHEMAS, <NOM>_DB_PWD pour chaque nom, BACKUP_DB_PWD, CDC_DB_PWD (environnement du conteneur).
# Ordre : public fermé à PUBLIC + pgcrypto ; rôles et schémas des services ; rôles transverses backup_ro
# (lecture seule : sauvegarde, Grafana, lake, générateur) et svc_cdc (REPLICATION, Debezium) ; droits par
# défaut de backup_ro ; enfin les tables : /sql/[0-9]*.sql dans l'ordre (01_orders ... 10_maintenance, 11_shop).
# Rejouer : make reset (efface les données) puis make up ; sur une base existante : add-schema.sh, migrations/.
# Exécuté UNE fois par l'image postgres, au premier démarrage (volume vide).
# Générique : pour chaque nom de PG_SERVICE_SCHEMAS, crée le rôle svc_<nom> (mot de passe <NOM>_DB_PWD)
# et le schéma <nom> qui lui appartient. Un service ne peut pas lire le schéma d'un autre.
# Puis exécute dans l'ordre les fichiers /sql/*.sql (tables de chaque service), s'il y en a.
set -euo pipefail
psql_() { psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" "$@"; }

psql_ -c "REVOKE ALL ON SCHEMA public FROM PUBLIC;" -c "CREATE EXTENSION IF NOT EXISTS pgcrypto;"
for name in $PG_SERVICE_SCHEMAS; do
  var="$(echo "$name" | tr 'a-z' 'A-Z')_DB_PWD"; pwd="${!var:-}"
  [ -z "$pwd" ] && { echo "Mot de passe $var absent du .env"; exit 1; }
  psql_ -v name="$name" -v pwd="$pwd" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', 'svc_' || :'name', :'pwd') \gexec
SELECT format('CREATE SCHEMA %I AUTHORIZATION %I', :'name', 'svc_' || :'name') \gexec
SELECT format('ALTER ROLE %I SET search_path = %I', 'svc_' || :'name', :'name') \gexec
SQL
  echo "schéma $name et rôle svc_$name créés"
done

# Rôles transverses : sauvegarde (lecture seule) et capture des changements (Debezium)
psql_ -v bpwd="$BACKUP_DB_PWD" -v cpwd="$CDC_DB_PWD" <<'SQL'
SELECT format('CREATE ROLE backup_ro LOGIN PASSWORD %L', :'bpwd') \gexec
SELECT format('CREATE ROLE svc_cdc LOGIN REPLICATION PASSWORD %L', :'cpwd') \gexec
SQL

# Lecture seule pour le rôle de sauvegarde (et Grafana), sur chaque schéma de service
# (tables, et séquences : pg_dump lit leur valeur courante)
for name in $PG_SERVICE_SCHEMAS; do
  psql_ -v name="$name" <<'SQL'
SELECT format('GRANT USAGE ON SCHEMA %I TO backup_ro', :'name') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON TABLES TO backup_ro', 'svc_' || :'name', :'name') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON SEQUENCES TO backup_ro', 'svc_' || :'name', :'name') \gexec
SQL
done

# Tables des services : seulement les fichiers numérotés (demo_explain.sql n'est pas exécuté)
for f in /sql/[0-9]*.sql; do
  [ -e "$f" ] || continue
  echo ">> $f"; psql_ -f "$f"
done
