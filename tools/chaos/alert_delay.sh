#!/usr/bin/env bash
# Mesure du délai entre une panne et son alerte (cible du rôle admin : moins de 10 s).
# Lancé par : make alert-delay (= alert_delay.sh payments). Usage : alert_delay.sh <service> [stop|pause].
#   stop  : conteneur arrêté (docker compose stop) ; pause : processus gelé (docker compose pause), le conteneur reste
#           listé mais ne répond plus, comme un service bloqué.
# Exige le profil obs (Prometheus sur PROMETHEUS_PORT, lu dans .env). Interroge l'API de Prometheus toutes les 0,5 s :
#   1. statut « dégradé » : up{service=<svc>} == 0 ou cible disparue (c'est ce que lit l'onglet Observabilité,
#      GET /v1/platform/health) ;
#   2. alerte : ALERTS{alertname="ServiceDown", service=<svc>, alertstate="firing"} (observability/prometheus/rules.yml).
# Puis relance le service et mesure le retour à up == 1. Sortie : trois délais en secondes. Aucune autre action.
set -euo pipefail
svc=${1:-payments}; mode=${2:-stop}
port=$(grep -E '^PROMETHEUS_PORT=' .env | cut -d= -f2); port=${port:-9090}
q() { curl -sf --get "http://127.0.0.1:${port}/api/v1/query" --data-urlencode "query=$1" |
      python3 -c 'import json,sys; r=json.load(sys.stdin)["data"]["result"]; print(r[0]["value"][1] if r else "none")'; }
now() { date +%s.%N; }
since() { python3 -c "print(f'{$(now) - $1:.1f}')"; }

[ "$(q "up{service=\"$svc\"}")" = "1" ] || { echo "$svc n'est pas surveillé ou déjà en panne"; exit 1; }
echo ">> panne de $svc ($mode)"
if [ "$mode" = pause ]; then docker compose pause "$svc" >/dev/null; else docker compose stop "$svc" >/dev/null 2>&1; fi
t0=$(now); degraded=""; alert=""
while [ -z "$alert" ]; do
  if [ -z "$degraded" ] && [ "$(q "up{service=\"$svc\"}")" != "1" ]; then degraded=$(since "$t0"); echo "   statut dégradé après ${degraded} s"; fi
  if [ "$(q "ALERTS{alertname=\"ServiceDown\",service=\"$svc\",alertstate=\"firing\"}")" = "1" ]; then alert=$(since "$t0"); fi
  if python3 -c "import sys; sys.exit(0 if $(now) - $t0 > 120 else 1)"; then alert="aucune alerte en 120 s"; break; fi
  sleep 0.5
done
echo "   alerte ServiceDown après ${alert} s"
echo ">> relance de $svc"
if [ "$mode" = pause ]; then docker compose unpause "$svc" >/dev/null; else docker compose start "$svc" >/dev/null 2>&1; fi
t1=$(now)
until [ "$(q "up{service=\"$svc\"}")" = "1" ]; do sleep 0.5; done
echo "   de nouveau OK après $(since "$t1") s"
echo "Résultat : dégradé ${degraded:-?} s · alerte ${alert} · cible admin < 10 s"
