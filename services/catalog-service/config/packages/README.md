# services/catalog-service/config/packages : réglages des bundles Symfony

## 1. Présentation et rôle

Réglages des deux bundles activés par `config/bundles.php` :

- **FrameworkBundle** (`framework.yaml`) : secret applicatif, gestion des erreurs PHP ;
- **MonologBundle** (`monolog.yaml`) : un handler unique qui écrit les logs en JSON sur la sortie standard
  avec le formateur commun `WatchStore\Common\JsonLogFormatter`.

C'est ce dossier qui fait respecter au catalogue la convention de logs du monorepo
(`contracts/logs/log_record.schema.json`, même format que les services Python).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ENV["APP_SECRET<br/>(CATALOG_APP_SECRET)"] --> FW["framework.yaml"]
  CODE["Code du catalogue<br/>LoggerInterface"] --> MONO["monolog.yaml<br/>handler stdout"]
  MONO -->|"formatter"| FMT["JsonLogFormatter<br/>libs/php/watchstore-common"]
  FMT -->|"stdout JSON"| DOCKER["pilote Docker fluentd"]
  DOCKER --> FB["Fluent Bit"]
  FB --> LOKI[("Loki")]
  FB -->|"category=audit"| KAFKA[["Kafka<br/>watchstore.audit.v1"]]
```

Entrant : le noyau Symfony charge ces fichiers ; les classes du service et de la bibliothèque commune
écrivent dans le `LoggerInterface` (JwtVerifier, TelemetrySubscriber).
Sortant : la sortie standard du conteneur, collectée par Fluent Bit (pilote Docker `fluentd`).

## 3. Structure détaillée

```
packages/
├── framework.yaml
└── monolog.yaml
```

| Fichier | Rôle |
|---|---|
| `framework.yaml` | `secret: %env(APP_SECRET)%` ; `http_method_override: false` ; `handle_all_throwables: true` (toute erreur passe par `kernel.exception`, donc par `AccessDeniedListener` et `TelemetrySubscriber`) ; `php_errors.log: true` (erreurs PHP journalisées). |
| `monolog.yaml` | Handler `stdout` : `type: stream`, `path: php://stdout`, `level: '%env(default:log_level_default:LOG_LEVEL)%'`, `formatter: WatchStore\Common\JsonLogFormatter` (service déclaré dans `config/services.yaml` avec l'argument `catalog`). |

## 4. Fonctionnement technique et fonctionnel

Chaque log devient une ligne JSON :

```json
{"ts":"2026-11-04T10:12:03+01:00","level":"warning","service":"catalog","language":"php","category":"audit",
 "msg":"access_denied","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","http_code":403,"reason":"role_not_allowed",
 "user_sub":"…","method":"GRAPHQL","path":"Mutation.archiveProduct"}
```

- `category` vaut `app` par défaut ; `audit` pour les refus d'accès (ils rejoignent le journal d'audit chaîné
  du service Logs, via Kafka, si le profil `stream` tourne).
- `trace_id` vient du span OpenTelemetry courant (ouvert par `TelemetrySubscriber`).
- Le niveau minimum vient de `LOG_LEVEL` (posée par compose, `INFO` dans `.env.example`, casse indifférente :
  `debug`, `info`, `warning`, `error`…) ; `info` si elle est absente ou vide (`log_level_default`).

## 5. Flux de données et interactions

1. Le code appelle `$logger->warning('access_denied', [...])` (par exemple `JwtVerifier::deny`).
2. Monolog transmet l'enregistrement au handler `stdout`, qui le formate avec `JsonLogFormatter`.
3. La ligne part sur `php://stdout` ; Docker l'envoie à Fluent Bit (`localhost:24224`, étiquette `docker.<conteneur>`).
4. Fluent Bit normalise et masque (emails, jetons), envoie tout à Loki et duplique les lignes `audit` vers Kafka.

## 6. Démarrage et exécution

Aucune commande propre ; pris en compte au démarrage du service (`make up`, `make restart s=catalog`).

| Variable | Rôle | Défaut |
|---|---|---|
| `APP_SECRET` | secret Symfony | `CATALOG_APP_SECRET` du `.env` (`CHANGE_ME` dans `.env.example`, valeur aléatoire posée par `make init`) |
| `LOG_LEVEL` | niveau minimum des logs (`monolog.yaml`) | `INFO` (`.env.example`) ; `info` si absente ou vide |

Dépendances : Fluent Bit (démarré avant le service, `depends_on`) pour la collecte ; Loki pour la lecture.

## 7. Exemples pratiques

```bash
make logs s=catalog                                       # lignes JSON brutes
docker compose logs catalog | grep '"category":"audit"'   # refus d'accès
```

Dans Grafana (profil `obs`) → Explore → Loki : `{service="catalog"} | json | level="warning"`.
Avec l'API Logs (rôle admin) : `GET /v1/logs/search?service=catalog&category=audit`.

| Pour… | Ouvrir |
|---|---|
| changer le niveau minimum | `LOG_LEVEL` dans `.env` puis `make restart s=catalog` |
| changer les champs écrits | `libs/php/watchstore-common/src/JsonLogFormatter.php` |
| changer la gestion des erreurs PHP | `framework.yaml` |

## 8. Guide de navigation et de maintenance

- Une valeur de `LOG_LEVEL` inconnue de Monolog (ex. `VERBOSE`) fait échouer le démarrage du noyau
  Symfony : `make logs s=catalog`.
- Ne pas ajouter de handler fichier : les conteneurs écrivent uniquement sur la sortie standard.
- Piège : un champ de contexte nommé comme un champ du format (`level`, `msg`…) ne l'écrase pas, car le
  formateur fusionne le contexte **après** les champs communs (`+` en PHP garde la première valeur).
- Les niveaux Monolog `notice`, `alert` et `emergency` n'existent pas dans l'enum `level` du contrat de logs ;
  éviter de les utiliser.

Liens : [README parent](../README.md) · [README du service](../../README.md)
