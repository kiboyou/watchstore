#!/usr/bin/env bash
# Démo tolérance aux pannes : arrêt brutal (SIGKILL) du driver Spark Structured Streaming pendant le trafic.
# Au redémarrage, chaque requête repart de son checkpoint ; puis `make check-counts` doit afficher un écart de 0.
# Lancé par : make chaos-spark (profil stream démarré : conteneur spark-streaming).
# Agit sur  : le conteneur spark-streaming (docker compose kill -s SIGKILL, pause de 10 s, docker compose start),
#             avec --profile stream : sans ce profil, Compose ne connaît pas le service (« no such service »).
# Preuve    : offsets Kafka et état des agrégations dans s3a://watchstore-checkpoints/spark-streaming/<requête>
#             (MinIO), micro-lot interrompu rejoué à l'identique, écritures idempotentes dans analytics (ADR-009).
# Suivi     : http://localhost:${SPARK_UI_PORT:-4040} (onglet Structured Streaming) et les logs du conteneur.
set -euo pipefail
DC="docker compose --profile stream"
before=$($DC exec -T spark-streaming curl -sf localhost:9108/status 2>/dev/null || true)
echo ">> kill -9 du driver Spark"; $DC kill -s SIGKILL spark-streaming
sleep 10
echo ">> redémarrage"; $DC start spark-streaming
echo ">> reprise depuis les checkpoints (jusqu'à 3 min : téléchargement des jars au premier lancement seulement)"
for _ in $(seq 1 36); do
  if $DC logs --since 60s spark-streaming 2>/dev/null | grep -q "requête fraud_amount démarrée"; then break; fi
  sleep 5
done
$DC logs --since 90s spark-streaming 2>/dev/null | grep -E "requête .* démarrée|Resuming at batch|ERROR" | tail -20 || true
[ -n "$before" ] && echo ">> micro-lots avant l'arrêt : $before" | cut -c1-400
echo ">> puis lancer : make check-counts (écart attendu : 0)"
