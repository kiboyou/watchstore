#!/usr/bin/env bash
# Sauvegarde puis restauration testée (livrable volet 1).
# Lancé par `make backup-check` dans le conteneur ponctuel « backup » (profil backup, tools/compose.yaml,
# image tools/backup). Variables lues depuis l'environnement (passées depuis le .env par Compose).
# Entrées  : PostgreSQL (rôle backup_ro : TOUS les schémas qu'il peut lire, découverts dans la base, soit un par nom
#            de PG_SERVICE_SCHEMAS (orders inventory payments auth analytics logs shop...) plus audit), MongoDB
#            (utilisateur backup pour le dump, root MONGO_ROOT_USER pour la restauration ; base catalog),
#            MinIO (MINIO_ROOT_USER / MINIO_ROOT_PASSWORD).
# Sorties  : /backups/<horodatage>/ (<schéma>.dump format custom, catalog.archive gzip), copié dans le bucket versionné
#            watchstore-backups ; base PostgreSQL jetable restore_check (toutes les tables comparées puis base
#            supprimée) ; base MongoDB jetable restore_check (archive restaurée, chaque collection comparée au nombre
#            de documents sauvegardés, puis collections supprimées : la base disparaît avec sa dernière collection).
# Code retour : 0 si tous les comptages concordent, 1 au premier écart (ou à la première commande en échec).
set -euo pipefail
PGUSER_=${POSTGRES_USER:-postgres}
PGDB=${POSTGRES_DB:-watchstore}
MC=$(command -v mc || command -v mcli)
STAMP=$(date +%Y%m%d_%H%M%S)
OUT=/backups/$STAMP && mkdir -p "$OUT"
MONGO_RO="mongodb://backup:${MONGO_BACKUP_PWD}@mongo:27017/?replicaSet=rs0&authSource=admin"
MONGO_SU="mongodb://${MONGO_ROOT_USER}:${MONGO_ROOT_PASSWORD}@mongo:27017/?replicaSet=rs0&authSource=admin"
psql_su() { PGPASSWORD=$POSTGRES_PASSWORD psql -h postgres -U "$PGUSER_" -v ON_ERROR_STOP=1 -tA "$@"; }

# 1. Sauvegarde PostgreSQL (format custom, un fichier par schéma) et MongoDB
# Schémas lisibles par backup_ro (droits posés par l'init et par data/databases/postgres/add-schema.sh) : un service ajouté
# est donc sauvegardé sans modifier ce script.
SCHEMAS=$(PGPASSWORD=$BACKUP_DB_PWD psql -h postgres -U backup_ro -d "$PGDB" -tA -c \
  "SELECT nspname FROM pg_namespace WHERE has_schema_privilege(oid, 'USAGE')
     AND nspname NOT IN ('public', 'information_schema') AND nspname NOT LIKE 'pg\_%' ORDER BY 1")
[ -n "$SCHEMAS" ] || { echo "ÉCHEC : aucun schéma lisible par backup_ro"; exit 1; }
echo "Schémas sauvegardés : $(echo $SCHEMAS)"
for s in $SCHEMAS; do
  PGPASSWORD=$BACKUP_DB_PWD pg_dump -h postgres -U backup_ro -d "$PGDB" -n "$s" -Fc -f "$OUT/$s.dump"
done
# Le journal de mongodump donne la liste des collections et leur nombre de documents au moment du dump
mongodump --uri="$MONGO_RO" --db=catalog --archive="$OUT/catalog.archive" --gzip 2> /tmp/mongodump.log \
  || { cat /tmp/mongodump.log; exit 1; }
# « done dumping `catalog.products` (120 documents) » -> « products 120 »
DUMPED=$(sed -n 's/.*done dumping `\{0,1\}catalog\.\([^` ]*\)`\{0,1\} (\([0-9]*\) document.*/\1 \2/p' /tmp/mongodump.log)
[ -n "$DUMPED" ] || { echo "ÉCHEC : aucune collection lue dans le journal de mongodump"; cat /tmp/mongodump.log; exit 1; }

# 2. Copie vers MinIO (bucket watchstore-backups, versionné)
$MC alias set minio http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
$MC cp --recursive "$OUT/" "minio/watchstore-backups/$STAMP/"   # contenu de $OUT (sans répéter <STAMP>/)

# 3. Test de restauration PostgreSQL dans une base jetable, puis comparaison des comptages
PGPASSWORD=$POSTGRES_PASSWORD dropdb -h postgres -U "$PGUSER_" --if-exists restore_check   # reste d'un essai interrompu
PGPASSWORD=$POSTGRES_PASSWORD createdb -h postgres -U "$PGUSER_" restore_check
# pg_dump -n n'emporte pas les extensions installées DANS un schéma sauvegardé (vector dans assistant) : elles sont
# recréées d'abord dans la base jetable, et l'entrée SCHEMA du dump est alors sautée (schéma déjà créé).
IN_LIST=$(printf "'%s'," $SCHEMAS); IN_LIST=${IN_LIST%,}
EXTS=$(psql_su -d "$PGDB" -c "SELECT n.nspname || ' ' || e.extname FROM pg_extension e
  JOIN pg_namespace n ON n.oid = e.extnamespace WHERE n.nspname IN ($IN_LIST)")
while read -r s e; do
  [ -n "$s" ] || continue
  psql_su -d restore_check -c "CREATE SCHEMA IF NOT EXISTS \"$s\"" -c "CREATE EXTENSION IF NOT EXISTS \"$e\" SCHEMA \"$s\"" >/dev/null
done <<< "$EXTS"
for s in $SCHEMAS; do
  if grep -q "^$s " <<< "$EXTS"; then
    PGPASSWORD=$POSTGRES_PASSWORD pg_restore -l "$OUT/$s.dump" | grep -v " SCHEMA - $s " > "$OUT/$s.list"
    PGPASSWORD=$POSTGRES_PASSWORD pg_restore -h postgres -U "$PGUSER_" -d restore_check --no-owner -L "$OUT/$s.list" "$OUT/$s.dump"
  else
    PGPASSWORD=$POSTGRES_PASSWORD pg_restore -h postgres -U "$PGUSER_" -d restore_check --no-owner "$OUT/$s.dump"
  fi
done
# Toutes les tables des schémas sauvegardés (tables partitionnées comptées par leur parent, sans les partitions) ;
# le script échoue au premier comptage différent
TABLES=$(psql_su -d "$PGDB" -c "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname IN ($IN_LIST) AND c.relkind IN ('r', 'p') AND NOT c.relispartition ORDER BY 1")
for t in $TABLES; do
  a=$(psql_su -d "$PGDB" -c "SELECT count(*) FROM $t")
  b=$(psql_su -d restore_check -c "SELECT count(*) FROM $t" 2>/dev/null) || b="table absente"
  [ "$a" = "$b" ] || { echo "ÉCHEC $t : $a lignes en base, restaurées : $b"; exit 1; }
  echo "OK $t : $a lignes"
done
PGPASSWORD=$POSTGRES_PASSWORD dropdb -h postgres -U "$PGUSER_" restore_check

# 4. Test de restauration MongoDB : archive restaurée sous restore_check.*, comptée collection par collection
mongorestore --uri="$MONGO_SU" --archive="$OUT/catalog.archive" --gzip --quiet --drop \
  --nsInclude='catalog.*' --nsFrom='catalog.*' --nsTo='restore_check.*'
while read -r c n; do
  b=$(mongoexport --uri="$MONGO_SU" --db=restore_check --collection="$c" --quiet | wc -l)
  [ "$n" = "$b" ] || { echo "ÉCHEC catalog.$c : $n documents sauvegardés, $b restaurés"; exit 1; }
  echo "OK catalog.$c : $n documents"
done <<< "$DUMPED"
# Nettoyage sans mongosh (absent de l'image) : --drop sur une entrée vide supprime la collection, et MongoDB
# supprime la base restore_check avec sa dernière collection
while read -r c _; do
  mongoimport --uri="$MONGO_SU" --db=restore_check --collection="$c" --drop --file=/dev/null --quiet
done <<< "$DUMPED"
echo "Sauvegarde $STAMP restaurée et vérifiée (PostgreSQL et MongoDB)"
