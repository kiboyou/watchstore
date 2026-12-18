#!/usr/bin/env bash
# Crée .env depuis .env.example en remplaçant chaque valeur CHANGE_ME par un secret aléatoire,
# puis génère la paire de clés JWT (RS256). Si .env existe déjà, le complète seulement : chaque clé de .env.example
# absente de .env y est ajoutée (secret aléatoire si sa valeur est CHANGE_ME, valeur de .env.example sinon) ;
# une valeur déjà présente dans .env n'est jamais modifiée.
# Lancé par : make init (et donc par make config, up, up-*), le hook pre-commit compose-config, la CI (log-pipeline).
# Entrées  : .env.example (racine), openssl (rand -hex 16, genpkey RSA 2048).
# Sorties  : .env (chmod 600) ; secrets/jwt_private.pem (chmod 600, monté par Auth seul) et secrets/jwt_public.pem
#            (monté par tous les services) ; secrets/connect.properties (CDC_DB_PWD, MONGO_CDC_PWD, chmod 600),
#            lu par Kafka Connect (Debezium) via ${file:/run/secrets/connect.properties:...}.
# Idempotent : valeurs de .env et clés existantes conservées (seules les clés manquantes sont ajoutées, en fin de
#            fichier) ; connect.properties est réécrit à chaque appel depuis .env.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f .env.example ]; then
  echo "ERREUR : .env.example est introuvable dans $(pwd)."
  echo "C'est un fichier caché (son nom commence par un point) : il a sans doute été oublié lors de la copie."
  echo "Vérifiez avec : ls -a    puis recopiez le dossier complet avec : cp -a <dossier-décompressé>/. ."
  exit 1
fi
# Seules les VALEURS (lignes CLE=...) sont remplacées : les commentaires qui citent CHANGE_ME restent intacts.
with_secrets() {
  local line="$1"
  if [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; then
    while [[ "$line" == *CHANGE_ME* ]]; do
      line="${line/CHANGE_ME/$(openssl rand -hex 16)}"
    done
  fi
  printf '%s\n' "$line"
}
if [ -f .env ]; then
  # Complétion : une variable ajoutée à .env.example après la création de .env (ex. SHOP_DB_PWD) y est recopiée
  added=()
  while IFS= read -r line; do
    [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)= ]] || continue
    key="${BASH_REMATCH[1]}"
    grep -q "^${key}=" .env && continue
    [ ${#added[@]} -eq 0 ] && { [ -z "$(tail -c 1 .env)" ] || echo; printf '# Ajouté par make init le %s (clés nouvelles de .env.example)\n' "$(date +%F)"; } >> .env
    with_secrets "$line" >> .env
    added+=("$key")
  done < .env.example
  if [ ${#added[@]} -eq 0 ]; then
    echo ".env existe déjà et est complet : rien n'est modifié (supprimez-le pour le régénérer)."
  else
    echo ".env complété (valeurs existantes conservées) : ${added[*]}"
    [[ " ${added[*]}" == *_DB_PWD* ]] \
      && echo "Base PostgreSQL déjà initialisée ? Un nouveau <NOM>_DB_PWD exige make db-add-schema NAME=<nom> (ou make reset)."
  fi
  # Liste des schémas : jamais réécrite (valeur existante), mais un nom ajouté depuis à .env.example est signalé
  ex_schemas=$(sed -n 's/^PG_SERVICE_SCHEMAS="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' .env.example)
  cur_schemas=$(sed -n 's/^PG_SERVICE_SCHEMAS="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' .env)
  for name in $ex_schemas; do
    [[ " $cur_schemas " == *" $name "* ]] \
      || echo "ATTENTION : schéma « $name » de .env.example absent de PG_SERVICE_SCHEMAS dans .env (à ajouter à la main)."
  done
else
  while IFS= read -r line; do with_secrets "$line"; done < .env.example > .env
  chmod 600 .env
  echo ".env créé avec des secrets aléatoires."
fi
mkdir -p secrets
if [ ! -f secrets/jwt_private.pem ]; then
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out secrets/jwt_private.pem 2>/dev/null
  openssl rsa -in secrets/jwt_private.pem -pubout -out secrets/jwt_public.pem 2>/dev/null
  chmod 600 secrets/jwt_private.pem
  echo "Clés JWT générées dans secrets/."
fi
# Fichier de secrets lu par Kafka Connect (Debezium) pour ne pas mettre de mot de passe dans les connecteurs
set -a; source .env; set +a
printf 'CDC_DB_PWD=%s\nMONGO_CDC_PWD=%s\n' "$CDC_DB_PWD" "$MONGO_CDC_PWD" > secrets/connect.properties
chmod 600 secrets/connect.properties
