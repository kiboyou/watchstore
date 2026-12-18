#!/bin/sh
# data/kafka/connect/register.sh : script du conteneur ponctuel connect-init (image curlimages/curl, profil stream,
# data/kafka/compose.yaml ; data/kafka/connect est monté en lecture seule sur /kc).
# Entrée : chaque fichier /kc/connectors/*.json ({"name": ..., "config": {...}}).
# Effet : attend l'API REST de Kafka Connect (http://kafka-connect:8083), puis POST /connectors par fichier.
# S'il existe déjà (409), il est supprimé puis recréé pour que la configuration du fichier s'applique ;
# Debezium reprend ensuite à ses offsets, conservés sous le même nom (topic interne _connect_offsets).
# Sortie : « <fichier> : OK » par connecteur ; code 1 au premier échec (code HTTP différent de 201).
# Rejouer : docker compose --profile stream up connect-init
set -eu
until curl -sf http://kafka-connect:8083/connectors >/dev/null; do echo "attente de Kafka Connect"; sleep 3; done
post() { curl -s -o /dev/null -w "%{http_code}" -X POST -H 'Content-Type: application/json' --data @"$1" http://kafka-connect:8083/connectors; }
for f in /kc/connectors/*.json; do
  [ -e "$f" ] || { echo "aucun connecteur"; exit 0; }
  code=$(post "$f")
  if [ "$code" = 409 ]; then
    name=$(grep -o '"name": *"[^"]*"' "$f" | head -1 | cut -d'"' -f4)
    curl -s -o /dev/null -X DELETE "http://kafka-connect:8083/connectors/$name"
    sleep 2; code=$(post "$f")
  fi
  case "$code" in 201) echo "$f : OK";; *) echo "$f : échec HTTP $code"; exit 1;; esac
done
