# observability/prometheus

## 1. Présentation et rôle

Configuration (`prometheus.yml`) et règles d'enregistrement et d'alerte (`rules.yml`) : statut dégradé,
lag Kafka, chaîne de logs (`LogPipelineStalled`), jobs batch du lake (`BatchJobNotSucceeded`). Prometheus
(image `prom/prometheus:${PROMETHEUS_VERSION}` = v2.54.1, profil `obs`, `observability/compose.yaml`)
découvre seul ses cibles par le socket Docker.

- Découverte automatique des conteneurs portant le label `prometheus.scrape=true` (job `watchstore`).
- Job dédié `pushgateway` avec `honor_labels: true` (métriques poussées par les jobs batch), exclu de la
  découverte automatique pour ne pas être collecté deux fois.
- **Pas d'Alertmanager** : aucune notification (mail, chat) n'est envoyée. Les alertes se consultent dans
  Prometheus, page `/alerts` (`http://localhost:${PROMETHEUS_PORT}/alerts`, profil `obs`), et dans Grafana
  (Alerting > Alert rules : règles de la source de données Prometheus), ou par la requête
  `ALERTS{alertstate="firing"}`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  DS["socket Docker"] -->|"docker_sd_configs (10 s)"| PR["prometheus :9090"]
  PR -->|"scrape 5 s"| T["services :8000/metrics<br/>traefik :8082, fluent-bit :2020,<br/>spark-streaming :9108, kafka-exporter :9308"]
  PR -->|"honor_labels"| PU["pushgateway :9091"]
  LK["jobs du lake"] -->|push| PU
  GR["Grafana"] -->|PromQL| PR
  DA["data/dashboard-api<br/>/v1/platform/health"] -->|"service:error_ratio:5m, up"| PR
```

Montages : `./observability/prometheus` → `/etc/prometheus:ro`, socket Docker en lecture seule (conteneur lancé en `root`
pour y accéder), volume `promdata`. Port hôte `PROMETHEUS_PORT` (9090).

## 3. Structure détaillée

```
observability/prometheus/
├── prometheus.yml
└── rules.yml
```

| Fichier | Rôle |
|---|---|
| `prometheus.yml` | intervalle global 5 s, `rule_files`, job `watchstore` (découverte Docker + réécritures), job `pushgateway` |
| `rules.yml` | groupe `watchstore` : 1 règle d'enregistrement, 5 alertes |

## 4. Fonctionnement technique et fonctionnel

**Job `watchstore`** (réécritures dans l'ordre) : garder `prometheus.scrape=true` ; garder le projet Compose
`watchstore` ; écarter `pushgateway` ; adresse = IP du conteneur + label `prometheus.port` (défaut 8000) ; chemin =
label `prometheus.path` (défaut `/metrics`) ; étiquettes `service` (nom du service Compose) et `language` (label
`watchstore.language`).

**Règles** :

| Nom | Type | Expression (résumé) | Seuil, durée |
|---|---|---|---|
| `service:error_ratio:5m` | enregistrement | part des réponses 5xx par `instance, service` sur 5 min | lue par le Dashboard (statut OK / dégradé, ADR-015) |
| `ServiceDown` | alerte critical | `up == 0` (jobs watchstore, pushgateway), ou service vu dans la dernière heure et absent maintenant (conteneur arrêté) ; groupe `disponibilite` évalué toutes les 2 s | 4 s |
| `ServiceErrorRateHigh` | alerte warning | 5xx > 1 % | 2 min |
| `KafkaConsumerLagHigh` | alerte warning | `kafka_consumergroup_lag` > 1000 | 1 min |
| `LogPipelineStalled` | alerte warning | Fluent Bit absent / muet, sortie Loki à 0 alors que l'entrée reçoit, ou échecs d'envoi | 2 min |
| `BatchJobNotSucceeded` | alerte warning | dernier succès d'un job batch il y a plus de 26 h | 5 min |

Un job batch jamais réussi depuis le démarrage de la Pushgateway (sans persistance) n'a pas de série : pas d'alerte.

## 5. Flux de données et interactions

Entrées : `/metrics` des conteneurs étiquetés (labels dans `services/*/compose.yaml`, `data/*/compose.yaml`, `gateway/`, `observability/`),
Pushgateway (`data/lakehouse/jobs/common.py`). Sorties : séries pour Grafana (`observability/grafana`) et pour
`data/dashboard-api` (`http://prometheus:9090`). Sans profil `obs`, `/v1/platform/health` répond 503.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `PROMETHEUS_VERSION` / `PUSHGATEWAY_VERSION` | versions | `v2.54.1` / `v1.10.0` |
| `PROMETHEUS_PORT` | port hôte | `9090` |
| `COMPOSE_PROJECT_NAME` | doit valoir `watchstore` (filtre de découverte) | `watchstore` |

```bash
make up-obs
docker compose restart prometheus     # après modification de prometheus.yml ou rules.yml
```

## 7. Exemples pratiques

```bash
curl -s 'http://localhost:9090/api/v1/query?query=up' | python3 -m json.tool | grep -E '"service"|"value"' | head
curl -s 'http://localhost:9090/api/v1/query?query=ALERTS{alertstate="firing"}'
make chaos-stock     # inventory arrêté 60 s : ServiceDown, statut dégradé dans Grafana
# Vérifier la syntaxe des règles avant de redémarrer
docker compose exec prometheus promtool check rules /etc/prometheus/rules.yml
```

## 8. Guide de navigation et de maintenance

- Surveiller un nouveau conteneur : labels `prometheus.scrape: "true"` (+ `prometheus.port`, `prometheus.path`
  si besoin) dans son compose ; rien à changer ici.
- Nouvelle alerte : `rules.yml`, puis `promtool check rules` et redémarrage.
- Pièges : un conteneur hors du projet `watchstore` est ignoré ; ne pas mettre le label `prometheus.scrape` sur la
  Pushgateway (collecte en double, étiquettes renommées en `exported_job`).
- Cibles et erreurs de collecte : http://localhost:9090/targets ; logs : `docker compose logs prometheus`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
