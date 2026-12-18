#!/usr/bin/env bash
# Ajoute un microservice au projet en une commande (Linux, macOS, WSL ou Git Bash).
#   scripts/new-service.sh <nom> <python|php> <route> [db|nodb]
#   ex. scripts/new-service.sh search python /v1/search db
# Effets : dossier services/<nom>-service créé depuis scripts/templates/<langage> (code en couches et Dockerfile,
#          fichiers existants conservés), services/<nom>-service/compose.yaml (service Docker « <nom> »,
#          qui sert aussi de nom d'hôte), ligne d'inclusion dans docker-compose.yml,
#          et si « db » : schéma PostgreSQL déclaré + mot de passe dans .env.example (et .env) et transmis au
#          conteneur postgres (data/databases/compose.yaml), sans quoi l'init d'un volume neuf échoue.
# Lancé par : make new-service NAME=... LANG=... ROUTE=... [DB=nodb].
# Entrées  : scripts/templates/<langage>/ (code de départ), scripts/templates/compose.template.yaml (jetons
#            __NAME__, __ROUTE_RULE__, __DB__..., lignes marquées « # @db » supprimées si nodb).
# Repères  : « # new-service: insérer ici » (docker-compose.yml), « # new-service-env: » (.env.example, .env)
#            et « # new-service-pg-env: » (environnement du service postgres, data/databases/compose.yaml).
# Ne crée PAS le schéma dans une base déjà initialisée : make db-add-schema NAME=<nom> (data/databases/postgres/add-schema.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=${1:?nom du service (minuscules, chiffres, tirets)}; LANG_=${2:?python ou php}; ROUTE=${3:?route publique, ex. /v1/search}; DB=${4:-db}
[[ "$NAME" =~ ^[a-z][a-z0-9-]{1,30}$ ]] || { echo "Nom invalide : $NAME"; exit 1; }
[[ "$LANG_" == python || "$LANG_" == php ]] || { echo "Langage : python ou php"; exit 1; }
[[ "$ROUTE" =~ ^/v[0-9]+/[a-z0-9/-]+$ ]] || { echo "Route invalide (ex. /v1/search)"; exit 1; }
DIR="$NAME-service"   # dossier (découpage Market) ; le service Docker et le nom d'hôte restent « $NAME »
[ -f "services/$DIR/compose.yaml" ] && { echo "services/$DIR/compose.yaml existe déjà"; exit 1; }

sedi() { if sed --version >/dev/null 2>&1; then sed -i "$@"; else sed -i '' "$@"; fi; }   # GNU ou BSD (macOS)
insert_before() {  # insert_before <fichier> <repère> <ligne>
  awk -v m="$2" -v l="$3" 'index($0, m) { print l } { print }' "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}

DB_NAME=$(echo "$NAME" | tr '-' '_'); DB_UPPER=$(echo "$DB_NAME" | tr 'a-z' 'A-Z')
LABEL=$([ "$LANG_" = python ] && echo "Python / FastAPI" || echo "PHP / Symfony")
mkdir -p "services/$DIR/tests"
cp -Rn "scripts/templates/$LANG_/." "services/$DIR/" 2>/dev/null || true
sed -e "s#__NAME__#$NAME#g" -e "s#__LANG__#$LANG_#g" -e "s#__LANG_LABEL__#$LABEL#g" -e "s#__DBUPPER__#$DB_UPPER#g" -e "s#__DB__#$DB_NAME#g" -e "s#__DIR__#$DIR#g" \
    -e "s#__ROUTE_RULE__#PathPrefix(\`$ROUTE\`)#g" scripts/templates/compose.template.yaml > "services/$DIR/compose.yaml"
if [ "$DB" = nodb ]; then sedi '/# @db$/d' "services/$DIR/compose.yaml"; else sedi 's/   # @db$//' "services/$DIR/compose.yaml"; fi
find "services/$DIR" -type f \( -name '*.py' -o -name '*.php' -o -name '*.md' -o -name Dockerfile \) | while read -r f; do
  sedi -e "s#__NAME__#$NAME#g" -e "s#__DIR__#$DIR#g" -e "s#__ROUTE__#$ROUTE#g" "$f"
done

insert_before docker-compose.yml "# new-service: insérer ici" "  - { path: services/$DIR/compose.yaml, project_directory: ., env_file: .env }"

if [ "$DB" != nodb ]; then
  for f in .env.example .env; do
    [ -f "$f" ] || continue
    sedi "s/^PG_SERVICE_SCHEMAS=\"\(.*\)\"$/PG_SERVICE_SCHEMAS=\"\1 $DB_NAME\"/" "$f"
    VALUE=$([ "$f" = .env ] && openssl rand -hex 16 || echo CHANGE_ME)
    insert_before "$f" "# new-service-env:" "${DB_UPPER}_DB_PWD=$VALUE"
  done
  # Le conteneur postgres doit recevoir le mot de passe : sinon l'init (volume neuf) s'arrête sur « ... absent du .env »
  grep -q "^ *${DB_UPPER}_DB_PWD:" data/databases/compose.yaml \
    || insert_before data/databases/compose.yaml "# new-service-pg-env:" "      ${DB_UPPER}_DB_PWD: \${${DB_UPPER}_DB_PWD}"
  echo "Base déjà initialisée ? Créer le schéma sans tout effacer : make db-add-schema NAME=$DB_NAME"
fi
echo "Service $NAME créé dans services/$DIR. Vérifier : make config ; démarrer : docker compose up -d --build $NAME"
echo "À faire ensuite : contrat contracts/openapi/$NAME.v1.yaml, .github/CODEOWNERS, matrice des droits."
