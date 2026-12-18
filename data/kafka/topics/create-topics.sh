#!/usr/bin/env bash
# data/kafka/topics/create-topics.sh : script du conteneur ponctuel kafka-init (image apache/kafka, profil stream,
# data/kafka/compose.yaml ; data/kafka/topics est monté en lecture seule sur /kafka), lancé quand le broker est sain.
# Entrée : /kafka/topics.txt, une ligne « nom partitions [options] » (lignes vides et commentaires # ignorés).
# Effet : crée chaque topic de topics.txt (idempotent : --if-not-exists), facteur de réplication 1 (un seul broker) ;
# chaque option devient un --config (retention.ms, cleanup.policy...).
# Un topic existant n'est PAS modifié (partitions, options) : utiliser kafka-topics.sh --alter ou kafka-configs.sh.
# Rejouer après ajout d'une ligne : docker compose run --rm kafka-init
set -euo pipefail
grep -v '^\s*#' /kafka/topics.txt | grep -v '^\s*$' | while read -r name parts opts; do
  args=(--bootstrap-server kafka:9092 --create --if-not-exists --topic "$name" --partitions "$parts" --replication-factor 1)
  for o in $opts; do args+=(--config "$o"); done
  /opt/kafka/bin/kafka-topics.sh "${args[@]}"
done
echo "topics prêts"
