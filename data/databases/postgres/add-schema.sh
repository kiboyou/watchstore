#!/usr/bin/env bash
# data/databases/postgres/add-schema.sh : exécuté sur la machine (pas dans un conteneur), depuis la racine du dépôt.
# Ajoute le schéma et le rôle d'un nouveau service à une base DÉJÀ initialisée (sans tout effacer),
# là où init/00_roles_and_schemas.sh ne sera plus rejoué.
# Usage (depuis la racine) : make db-add-schema NAME=<nom>
# Entrées : .env (POSTGRES_USER, POSTGRES_DB et <NOM>_DB_PWD, obligatoire) ; conteneur postgres démarré.
# Effet : rôle svc_<nom> (LOGIN), schéma <nom> qui lui appartient, search_path du rôle = <nom>, puis, comme
# init/00_roles_and_schemas.sh, lecture seule pour backup_ro (sauvegarde, Grafana) : USAGE sur le schéma et droits
# par défaut SELECT sur les tables et séquences que svc_<nom> y créera.
# Ne fait PAS : les tables du service (fichier de migrations/ ou sql/), l'ajout du nom à PG_SERVICE_SCHEMAS.
# Échoue si le rôle ou le schéma existe déjà (CREATE sans IF NOT EXISTS).
set -euo pipefail
set -a; source .env; set +a
NAME=${1:?nom du schéma}; VAR="$(echo "$NAME" | tr 'a-z' 'A-Z')_DB_PWD"; PWD_="${!VAR:?$VAR absent du .env}"
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v name="$NAME" -v pwd="$PWD_" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', 'svc_' || :'name', :'pwd') \gexec
SELECT format('CREATE SCHEMA %I AUTHORIZATION %I', :'name', 'svc_' || :'name') \gexec
SELECT format('ALTER ROLE %I SET search_path = %I', 'svc_' || :'name', :'name') \gexec
SELECT format('GRANT USAGE ON SCHEMA %I TO backup_ro', :'name') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON TABLES TO backup_ro', 'svc_' || :'name', :'name') \gexec
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON SEQUENCES TO backup_ro', 'svc_' || :'name', :'name') \gexec
SQL
echo "schéma $NAME et rôle svc_$NAME créés (lecture seule pour backup_ro)"
