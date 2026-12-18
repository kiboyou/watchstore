#!/usr/bin/env bash
# Démo circuit breaker : arrête un service pendant N secondes, puis le relance.
# Pendant l'arrêt : 503 immédiat côté Commandes, jauge circuit_breaker_state = 2, statut « dégradé » dans Grafana.
# Lancé par : make chaos-stock (= stop_service.sh inventory 60). Usage : stop_service.sh <service> [secondes, 60 par défaut].
# Agit sur  : le conteneur du service nommé (docker compose stop, puis start), depuis la racine du dépôt.
# À observer : réponses 503 DEPENDENCY_UNAVAILABLE de POST /v1/orders, métrique circuit_breaker_state{target="inventory"},
#              GET /v1/platform/health (profil obs) ; disjoncteur réglé dans services/orders-service/app/core/config.py.
set -euo pipefail
svc=${1:?service}; secs=${2:-60}
echo ">> arrêt de $svc pour $secs s"; docker compose stop "$svc"
sleep "$secs"
echo ">> redémarrage de $svc"; docker compose start "$svc"
