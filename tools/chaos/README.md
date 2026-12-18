# tools/chaos/ : pannes volontaires pour les démonstrations

## 1. Présentation et rôle

Deux scripts Bash qui provoquent des pannes **contrôlées** pendant que la pile tourne, pour montrer deux
propriétés exigées par le sujet :

| Script | Cible make | Panne | Ce qu'on démontre |
|---|---|---|---|
| `stop_service.sh` | `make chaos-stock` (= `stop_service.sh inventory 60`) | Le service `inventory` est arrêté 60 s | Résilience de la Saga : timeouts, disjoncteur ouvert dans Orders, statut « dégradé » dans Grafana |
| `alert_delay.sh` | `make alert-delay` (`s=payments m=stop` par défaut, ou `m=pause`) | Le service est arrêté (ou gelé), puis relancé | Délai panne vers statut dégradé et vers alerte `ServiceDown` (cible admin < 10 s) ; mesures dans `tests/charge/README.md` |
| `kill_spark_streaming.sh` | `make chaos-spark` | `SIGKILL` du conteneur `spark-streaming` (le driver Spark), puis redémarrage | Reprise de chaque requête depuis son checkpoint, sans perte ni doublon en base (vérifiée par `make check-counts`) |

Les scripts tournent **sur la machine** (pas dans un conteneur) et pilotent Docker Compose depuis la racine du dépôt.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["Makefile<br/>chaos-stock, chaos-spark, alert-delay"] --> S1["stop_service.sh"]
  MK --> S3["alert_delay.sh"]
  MK --> S2["kill_spark_streaming.sh"]
  S1 -->|"docker compose stop / start"| INV["inventory"]
  S2 -->|"docker compose --profile stream kill -s SIGKILL / start"| TM["spark-streaming"]
  ORD["orders (Saga)"] -->|"HTTP réservations"| INV
  ORD -.->|"circuit_breaker_state"| PROM["Prometheus / Grafana"]
  TM -->|"checkpoints"| MINIO[("MinIO<br/>watchstore-checkpoints")]
  TM -->|"upsert idempotent"| AN[("PostgreSQL analytics")]
  CC["make check-counts"] -->|"Kafka vs analytics"| AN
```

Dépendances : uniquement le CLI `docker compose` (aucun protocole applicatif). Les effets s'observent dans les
réponses HTTP des services, dans Prometheus et Grafana (profil `obs`) et dans l'interface Spark (http://localhost:4040, profil `stream`).

## 3. Structure détaillée

```
tools/chaos/
├── README.md
├── alert_delay.sh
├── kill_spark_streaming.sh
└── stop_service.sh
```

| Fichier | Rôle |
|---|---|
| `stop_service.sh` | `stop_service.sh <service> [secondes]` : `docker compose stop`, pause (60 s par défaut), `docker compose start`. Générique : fonctionne pour n'importe quel service. **Point d'entrée** de `make chaos-stock`. |
| `alert_delay.sh` | `alert_delay.sh <service> [stop\|pause]` : panne, puis interrogation de l'API Prometheus (`PROMETHEUS_PORT`) toutes les 0,5 s jusqu'à `up` différent de 1 (statut dégradé) et `ALERTS{alertname="ServiceDown",alertstate="firing"}` ; relance et attend `up == 1`. Exige le profil `obs`. **Point d'entrée** de `make alert-delay`. |
| `kill_spark_streaming.sh` | Lit `/status` (port 9108), `docker compose --profile stream kill -s SIGKILL spark-streaming`, pause de 10 s, `docker compose --profile stream start spark-streaming`, puis attend dans les logs le redémarrage des requêtes (jusqu'à 3 min). **Point d'entrée** de `make chaos-spark`. |

## 4. Fonctionnement technique et fonctionnel

**Panne du stock (`chaos-stock`).** Pendant l'arrêt, chaque `POST /v1/orders` échoue à l'étape de réservation.
Le client résilient de Orders (`libs/python/watchstore_common/src/watchstore_common/resilience.py`, réglages dans
`services/orders-service/app/core/config.py` : `breaker_failure_threshold = 5`, `breaker_reset_timeout_s = 15.0`) :

1. compte les échecs réseau consécutifs ; la commande est annulée (`inventory_unavailable`) et l'API répond **503** ;
2. après 5 échecs, le disjoncteur **s'ouvre** : réponse immédiate `503 DEPENDENCY_UNAVAILABLE` avec `Retry-After: 15`,
   métrique `circuit_breaker_state{target="inventory"} = 2` ;
3. 15 s plus tard, demi-ouvert (une requête d'essai) ; quand `inventory` est revenu, un succès le referme (0).

`GET /v1/platform/health` (profil `obs`) passe la cible en `degraded` si elle ne répond plus ou dépasse 1 % d'erreurs
5xx sur 5 minutes.

**Panne de Spark Structured Streaming (`chaos-spark`).** Le `SIGKILL` empêche tout arrêt propre. Au redémarrage,
chaque requête repart de son checkpoint dans MinIO (`s3a://watchstore-checkpoints/spark-streaming/<requête>`) : le
micro-lot interrompu est rejoué avec les mêmes offsets et l'état du lot précédent. Les écritures dans `analytics` sont
idempotentes (`INSERT ... ON CONFLICT`) : rejouer un micro-lot ne crée pas de doublon en base (ADR-009, ADR-021). Le
topic `watchstore.alerts.v1` est au moins une fois : une alerte peut y être republiée.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant G as make demo (trafic)
  participant O as orders
  participant I as inventory
  participant S as stop_service.sh
  S->>I: docker compose stop inventory
  G->>O: POST /v1/orders
  O-xI: POST /v1/reservations (connexion refusée)
  O-->>G: 503 (x5, puis disjoncteur ouvert : 503 immédiat)
  S->>I: docker compose start inventory (après 60 s)
  O->>I: requête d'essai (demi-ouvert)
  I-->>O: 201
  O-->>G: 201 (disjoncteur refermé)
```

Pour Spark : trafic continu → `kill -9` du driver → redémarrage → reprise au checkpoint → `make check-counts`
compare `payment_captured` dans `watchstore.payments.v1` et `SUM(value)` de `analytics.kpi_windows`
(`metric = 'orders_count'`).

## 6. Démarrage et exécution

Prérequis : pile lancée depuis la racine (`make up-stream`, plus `make up-obs` pour voir Grafana), et de préférence du
trafic en cours (`make demo` dans un autre terminal). Les scripts n'utilisent aucune variable d'environnement ; leurs
paramètres sont positionnels.

| Paramètre | Script | Rôle | Défaut |
|---|---|---|---|
| `$1` | `stop_service.sh` | Nom du service Compose à arrêter | obligatoire (`inventory` via make) |
| `$2` | `stop_service.sh` | Durée de l'arrêt en secondes | `60` |

```bash
make chaos-stock                          # inventory arrêté 60 s
bash tools/chaos/stop_service.sh payments 30
make chaos-spark && sleep 120 && make check-counts
```

## 7. Exemples pratiques

```text
$ make chaos-stock
>> arrêt de inventory pour 60 s
>> redémarrage de inventory

$ make chaos-spark
>> kill -9 du driver Spark
>> redémarrage
>> reprise depuis les checkpoints (jusqu'à 3 min : téléchargement des jars au premier lancement seulement)
>> puis lancer : make check-counts (écart attendu : 0)

$ make check-counts
Kafka (payment_captured) : 1287
Spark (orders_count)      : 1287
Écart                     : 0
```

Observer le disjoncteur dans Prometheus (http://localhost:9090) : `circuit_breaker_state{target="inventory"}`.
Les KPI des 10 dernières minutes ne sont pas encore calculés (micro-lot toutes les 10 s, tolérance de retard de 10 min
de `kpi_payments`) : un écart positif juste après la reprise se résorbe quand le trafic continue.

## 8. Guide de navigation et de maintenance

- **Nouvelle panne** : un script ici (shebang + `set -euo pipefail`) et une cible `chaos-*` dans le `Makefile`.
- **Régler le disjoncteur** : `services/orders-service/app/core/config.py` (Python), `libs/php/watchstore-common/src/ResilientClient.php` (PHP).
- **Checkpoints** : `STREAMING_CHECKPOINTS` dans `data/spark-streaming/compose.yaml`, déclencheur par requête dans
  `data/spark-streaming/jobs/`.
- Logs : `make logs s=orders` (réponses 503 `DEPENDENCY_UNAVAILABLE`, message « inventory indisponible (circuit ouvert) »),
  `make logs s=spark-streaming` ; ou Grafana > Explore > Loki, `{service="orders"}`.
- `spark-streaming` est dans le profil `stream` : `kill_spark_streaming.sh` passe `--profile stream` à
  `docker compose kill` et `start` (sans lui, Compose répond « no such service »).
- Piège : sans trafic, ni le disjoncteur ni la reprise de Spark ne sont visibles.

---
Liens : [README parent](../README.md) · [traffic-generator/](../traffic-generator/README.md)
