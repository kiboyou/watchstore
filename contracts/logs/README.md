# contracts/logs/ : format commun d'une ligne de log

## 1. Présentation et rôle

Ce dossier définit le **format unique d'une ligne de log** dans tout WatchStore (ADR-020) : chaque service écrit une
ligne JSON par événement sur sa sortie standard, quel que soit son langage. Le collecteur Fluent Bit ramène aussi à
ce format les logs des composants qu'on ne contrôle pas (PostgreSQL, Kafka, Spark, Traefik...).

Ce format permet trois choses : la recherche par étiquettes dans Loki (`service`, `language`, `level`), le suivi d'une
requête de bout en bout (`trace_id`), et l'alimentation du **journal d'audit chaîné** (lignes `category = "audit"`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  S["contracts/logs/<br/>log_record.schema.json"]
  S -.-> PY["libs/python logs.py<br/>JsonFormatter"]
  S -.-> PHP["libs/php JsonLogFormatter.php<br/>(Monolog)"]
  S -.-> LUA["observability/fluent-bit/normalize.lua"]
  PY -->|"stdout JSON"| D["pilote Docker fluentd"]
  PHP -->|"stdout JSON"| D
  X["Spark, PostgreSQL, Kafka,<br/>Traefik (texte)"] --> D
  D --> FB["Fluent Bit<br/>parse + normalize + masque"]
  LUA --- FB
  FB -->|"tous"| LOKI[("Loki")]
  FB -->|"category = audit"| K[["Kafka<br/>watchstore.audit.v1"]]
  K --> LOGS["services/logs-service<br/>audit_chain.from_log_record"]
  LOKI --> LOGS
```

- **Producteurs** : `libs/python/watchstore_common/src/watchstore_common/logs.py` (`language="python"`),
  `libs/php/watchstore-common/src/JsonLogFormatter.php` (catalogue, configuré par
  `services/catalog-service/config/packages/monolog.yaml`).
- **Normalisation** : `observability/fluent-bit/normalize.lua` (complète `service`, `language`, `level`, `category`, `msg` et
  masque e-mails, jetons, JWT et numéros de carte).
- **Consommateurs** : Loki (étiquettes `service`, `language`, `level`), service Logs (recherche, trace, statistiques,
  et `services/logs-service/app/audit_chain.py` pour l'audit), contrat `contracts/openapi/logs.v1.yaml`.

## 3. Structure détaillée

```
contracts/logs/
├── README.md
└── log_record.schema.json
```

| Fichier | Rôle |
|---|---|
| `log_record.schema.json` | JSON Schema (draft 2020-12) d'une ligne de log. `additionalProperties: true` : des champs libres peuvent s'ajouter. Fichier JSON non commenté, décrit ci-dessous. Non généré. |

Champs (obligatoires : `ts`, `level`, `service`, `language`, `category`, `msg`) :

| Champ | Type / valeurs | Obligatoire | Sens |
|---|---|---|---|
| `ts` | string `date-time` | oui | horodatage de l'événement |
| `level` | `debug`, `info`, `warning`, `error`, `critical` | oui | niveau (Fluent Bit ramène `warn`, `fatal`, `panic`... à ces valeurs) |
| `service` | string (ex. `orders`, `catalog`, `spark-streaming`) | oui | émetteur ; déduit du nom de conteneur s'il manque |
| `language` | `python`, `php`, `java`, `typescript`, `infra` | oui | langage de l'émetteur |
| `category` | `app`, `access`, `audit`, `security` | oui | `audit` = action ou refus à conserver dans le journal infalsifiable ; `app` par défaut |
| `msg` | string | oui | **nom stable** de l'événement (`login_failed`, `saga_step`, `access_denied`...), pas une phrase libre |
| `trace_id` | string de 32 caractères hexadécimaux, ou `null` | non | identifiant OpenTelemetry de la requête |
| `span_id` | string ou `null` | non | span courant |
| `user_sub` | string ou `null` | non | identifiant technique de l'utilisateur, **jamais** un e-mail ni un nom |
| `http_code` | integer ou `null` | non | code HTTP (refus 401/403...) |
| `method` | string ou `null` | non | méthode HTTP |
| `path` | string ou `null` | non | chemin HTTP |

## 4. Fonctionnement technique et fonctionnel

- **Écriture** : en Python, `log(logger, niveau, "nom_stable", category="audit", user_sub=..., ...)` ;
  `setup_logging()` installe `JsonFormatter` sur le logger racine. En PHP, Monolog utilise `JsonLogFormatter`.
  Jamais d'écriture dans un fichier.
- **Collecte** (`observability/fluent-bit/fluent-bit.conf`) : entrée `forward` (pilote Docker `fluentd`), parseurs (JSON ou
  regex Spark / PostgreSQL / Kafka), filtre Lua `normalize`, puis `rewrite_tag` qui copie les lignes
  `category = audit` vers `audit.*` ; sorties Loki (`docker.*`) et Kafka `watchstore.audit.v1` (`audit.*`).
- **Audit** : `from_log_record()` transforme une ligne en entrée d'audit (`occurred_at` ← `ts`, `action` ← `msg`, champs
  inconnus dans `details`) ; chaque entrée est chaînée par `SHA-256(prev_hash + JSON canonique)`.
- **Validation** : le schéma n'est pas vérifié à l'exécution ni par `ci/validate_contracts.py`. La configuration
  Fluent Bit est vérifiée en CI (job `log-pipeline`, `--dry-run`).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant SVC as Service (Python ou PHP)
  participant FB as Fluent Bit
  participant LK as Loki
  participant K as Kafka audit.v1
  participant L as Service Logs
  SVC->>FB: {"ts":…,"level":"warning","service":"orders","language":"python","category":"audit","msg":"access_denied","http_code":403}
  FB->>FB: normalize.lua (masquage, valeurs par défaut)
  FB->>LK: ligne (étiquettes service, language, level)
  FB->>K: copie (category = audit)
  K->>L: consumer.py : from_log_record, chaînage, PostgreSQL audit.events
```

## 6. Démarrage et exécution

Fluent Bit et Loki font partie du socle (`make up`) ; la copie vers Kafka et le journal d'audit demandent le profil
`stream`.

| Variable | Rôle | Défaut |
|---|---|---|
| `LOG_LEVEL` | Niveau minimal des logs des services | `INFO` |
| `FLUENT_BIT_PORT` | Port d'entrée forward de Fluent Bit (utilisé par le démon Docker) | `24224` |
| `LOKI_RETENTION` | Rétention des logs dans Loki | `168h` |

## 7. Exemples pratiques

```bash
# Voir les lignes JSON brutes d'un service
docker compose logs --tail=5 orders
# {"ts":"2026-11-04T10:12:03.511+00:00","level":"info","service":"orders","language":"python","category":"app","msg":"saga_step",…}

# Rechercher via l'API (rôle admin)
curl -s "http://localhost:8080/v1/logs/search?service=orders&level=error" -H "Authorization: Bearer $TOKEN"

# Suivre une requête dans tous les services
curl -s "http://localhost:8080/v1/logs/trace/<trace_id>" -H "Authorization: Bearer $TOKEN"
```

Dans Grafana (Explore, source Loki) : `{service="orders", level="error"}`.

| Je cherche… | Fichier |
|---|---|
| Le formateur Python | `libs/python/watchstore_common/src/watchstore_common/logs.py` |
| Le formateur PHP | `libs/php/watchstore-common/src/JsonLogFormatter.php` |
| La normalisation et le masquage | `observability/fluent-bit/normalize.lua` |
| La transformation en audit | `services/logs-service/app/audit_chain.py` |

## 8. Guide de navigation et de maintenance

- **Nouveau champ** : l'ajouter ici (facultatif pour rester compatible), dans les deux formateurs ; s'il doit devenir
  une étiquette Loki, modifier `Labels` dans `observability/fluent-bit/fluent-bit.conf` (attention à la cardinalité).
- **Nouvelle catégorie** : enum `category` ici, puis règle `rewrite_tag` si elle doit partir dans Kafka.
- **Erreurs fréquentes** : journal d'audit vide (profil `stream` absent) ; ligne non JSON (ex. `print`) traitée comme
  texte brut ; donnée personnelle dans `msg` (doit être un nom stable, `user_sub` pour l'identité).
- **Logs du pipeline** : `docker compose logs fluent-bit`, `docker compose logs loki` ; alerte Prometheus
  `LogPipelineStalled`.

---
Liens : [README parent](../README.md)
