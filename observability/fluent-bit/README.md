# observability/fluent-bit

## 1. Présentation et rôle

Collecteur de logs de tous les conteneurs : parseurs, normalisation au format commun, masquage des données
sensibles, et routage (tout vers Loki, l'audit en plus vers Kafka). Décision : ADR-020 ; documentation de la chaîne :
`docs/logging.md`. Conteneur `fluent-bit` (image `fluent/fluent-bit:${FLUENT_BIT_VERSION}` = 3.1.9), toujours
démarré (`observability/logging.compose.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  C["tous les conteneurs<br/>(pilote Docker fluentd)"] -->|"forward :24224<br/>tag docker.&lt;nom&gt;"| FB["fluent-bit"]
  FB -->|"HTTP push, labels project/service/language/level"| LO[("loki :3100")]
  FB -->|"category=audit → tag audit.*"| K[["kafka : watchstore.audit.v1"]]
  K --> LG["services/logs-service → audit.events"]
  PR["Prometheus"] -->|":2020/api/v1/metrics/prometheus"| FB
```

Montage : `./observability/fluent-bit` → `/fluent-bit/etc:ro` ; commande `fluent-bit -c /fluent-bit/etc/fluent-bit.conf`.
Port hôte `FLUENT_BIT_PORT` (24224) : le pilote Docker se connecte à `localhost:24224` depuis l'hôte. Labels
`prometheus.scrape=true`, port 2020, chemin `/api/v1/metrics/prometheus`. `fluent-bit` et `loki` n'utilisent pas le
pilote fluentd eux-mêmes (pas de boucle).

## 3. Structure détaillée

```
observability/fluent-bit/
├── fluent-bit.conf     point d'entrée : SERVICE, INPUT, FILTER, OUTPUT
├── parsers.conf        parseurs json, spark, postgres, kafka
└── normalize.lua       format commun + masquage
```

| Fichier | Rôle |
|---|---|
| `fluent-bit.conf` | entrée `forward` ; filtre `parser` (json, spark, postgres, kafka) ; filtre `lua` (`normalize`) ; filtre `rewrite_tag` (copie `audit.*`) ; sorties `loki` et `kafka` |
| `parsers.conf` | un `[PARSER]` par format : JSON des services (`ts` ISO 8601), regex Log4j de Spark, regex PostgreSQL, regex Kafka |
| `normalize.lua` | fonction `normalize(tag, ts, record)` : `service`, `language`, `level`, `category`, `msg`, masquage |

## 4. Fonctionnement technique et fonctionnel

1. **Entrée** `forward` sur 24224 : chaque ligne arrive avec `log` (texte brut), `container_name`, `source`...
2. **Parseurs** sur `log`, `Reserve_Data On` (les autres champs sont gardés) : le premier qui réussit gagne.
3. **normalize.lua** :
   - `service` = nom du conteneur sans `/watchstore-` ni `-1` (sauf si déjà présent dans le JSON) ;
   - `language` = `java` pour `kafka-connect` ; `php` pour
     `catalog` ; `typescript` pour `frontend` ; sinon `infra` (les services Python l'écrivent eux-mêmes) ;
   - `level` ramené à `debug`, `info`, `warning`, `error`, `critical` (`fatal`, `panic` → `critical`) ;
   - `category` = `app` par défaut ; `msg` = `msg` ou la ligne brute ;
   - masquage dans `msg`, `path`, `exception` : emails (sauf `@watchstore.local`) → `***@***`, `Bearer xxx` →
     `Bearer ***`, JWT `eyJ...` → `***jwt***`, 16 chiffres groupés par 4 → `***carte***`.
4. **rewrite_tag** : si `category` = `audit`, une copie part sous l'étiquette `audit.docker.<nom>` (l'original
   continue).
5. **Sorties** : `loki` pour `docker.*` (labels `project=watchstore`, `service`, `language`, `level` ; corps JSON ;
   `container_id` et `source` retirés) ; `kafka` pour `audit.*` (`watchstore.audit.v1`, producteur idempotent,
   `acks=all`).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant S as service (stdout JSON)
  participant D as Docker (pilote fluentd)
  participant F as Fluent Bit
  participant L as Loki
  participant K as Kafka
  S->>D: {"level":"warning","category":"audit","msg":"access_denied ..."}
  D->>F: forward, tag docker.watchstore-orders-1
  F->>F: parser json, normalize.lua (masquage), rewrite_tag
  F->>L: ligne normalisée (service=orders)
  F->>K: copie audit.* → watchstore.audit.v1
```

Sans le profil `stream`, Kafka est absent : l'audit reste dans Loki mais n'atteint pas `audit.events`.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `FLUENT_BIT_VERSION` | version de l'image | `3.1.9` |
| `FLUENT_BIT_PORT` | port forward publié (utilisé par le pilote Docker des autres conteneurs) | `24224` |

```bash
make up                                # fluent-bit fait partie du socle
docker compose restart fluent-bit      # après une modification de configuration
# Vérification de syntaxe, comme la CI (.github/workflows/ci.yml, job log-pipeline)
docker run --rm -v "$PWD/infra/fluent-bit:/fluent-bit/etc" fluent/fluent-bit:3.1.9 \
  /fluent-bit/bin/fluent-bit -c /fluent-bit/etc/fluent-bit.conf --dry-run
```

## 7. Exemples pratiques

```bash
# Métriques du collecteur (entrées, sorties, retries)
docker compose exec prometheus wget -qO- http://fluent-bit:2020/api/v1/metrics/prometheus | head
# Les logs normalisés d'un service dans Loki (via Grafana Explore) :
#   {project="watchstore", service="orders", level="error"}
# Les événements d'audit :
#   {project="watchstore"} | json | category="audit"
```

## 8. Guide de navigation et de maintenance

| Besoin | Fichier |
|---|---|
| Nouveau format de log d'un composant tiers | `parsers.conf` + ligne `Parser` dans `fluent-bit.conf` |
| Nouvelle donnée à masquer | fonction `mask` de `normalize.lua` (et `services/logs-service/app/masking.py`, masquage à l'affichage) |
| Nouveau conteneur Java / PHP / TS sans champ `language` | tables `JAVA`, `PHP`, `TS` de `normalize.lua` |
| Nouvelle étiquette Loki | `Labels` de la sortie `loki` (garder peu de valeurs : cardinalité) |

- Pièges : la CI lance `--dry-run` ; un commentaire `#` doit être **sur sa propre ligne** (un commentaire en fin
  de ligne devient une partie de la valeur). Le pilote est asynchrone : un collecteur arrêté ne bloque pas les
  services, mais leurs lignes sont perdues pendant l'arrêt.
- Logs du collecteur : `docker compose logs fluent-bit` ; alerte Prometheus `LogPipelineStalled`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
