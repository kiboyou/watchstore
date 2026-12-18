# services/logs-service/app : code du service Logs

## 1. Présentation et rôle

Paquet Python `app`, chargé par uvicorn (`app.main:app`, port 8000) dans l'image construite par `../Dockerfile`.
Il offre une recherche sûre dans Loki (logs de tout le système) et tient le journal d'audit chaîné (`audit.events`).
Le code suit le découpage imposé par le cours : un dossier par responsabilité, comme les couches d'un projet Spring Boot.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik (api-chain)"] -->|"HTTP"| R["routers/<br/>logs.py, audit.py"]
  MAIN["main.py<br/>create_app, lifespan"] --> R
  R --> S["services/<br/>log_search, audit, logql, audit_chain"]
  S --> LC["clients/loki_client.py"] -->|"HTTP"| L[("Loki")]
  K[["Kafka watchstore.audit.v1"]] --> KC["clients/audit_consumer.py"] --> S
  S --> REPO["repositories/<br/>audit_repository.py"] -->|"SQL"| PG[("PostgreSQL audit")]
  S --> SEC["security/<br/>masking.py, roles.py"]
  MAIN --> CORE["core/config.py"]
```

## 3. Structure détaillée

```
app/
├── __init__.py
├── main.py                    point d'entrée : application, lifespan, inclusion des routers
├── routers/
│   ├── logs.py                /v1/logs/search, trace/{trace_id}, stats, services
│   └── audit.py               /v1/audit, /v1/audit/verify
├── services/
│   ├── log_search_service.py  _range, _query, recherche, vue par trace, statistiques
│   ├── logql.py               LogFilter, build(), InvalidFilter
│   ├── audit_service.py       append() (écriture chaînée), lecture, vérification
│   └── audit_chain.py         fonctions pures : from_log_record, entry_hash, source_key, verify, GENESIS
├── clients/
│   ├── loki_client.py         get() : seul point d'appel à Loki
│   └── audit_consumer.py      run() : consommateur Kafka avec reprise
├── repositories/
│   └── audit_repository.py    SQL de audit.events (verrou, INSERT chaîné, lectures)
├── security/
│   ├── roles.py               ADMIN = require_role("admin")
│   └── masking.py             mask() : expressions régulières de masquage
├── core/
│   └── config.py              Settings et instance settings
└── schemas/
    └── contract_models.py     GÉNÉRÉ depuis contracts/openapi/logs.v1.yaml
```

| Dossier | Équivalent Spring Boot | Rôle |
|---|---|---|
| `main.py` | classe `@SpringBootApplication` | `create_app`, lifespan (pool asyncpg 1 à 5, client httpx Loki délai 5 s, tâche `audit_consumer.run`), `include_router`. |
| `routers/` | `controller` | Routes réservées au rôle admin ; lisent les paramètres et appellent un service. |
| `schemas/` | `dto` | `contract_models.py` **généré**, non importé, comparé en CI. |
| `services/` | `service` | Période de 24 h au plus (422 `INVALID_RANGE`), filtres validés (422 `INVALID_FILTER`), 500 lignes au plus, tri, statistiques, chaîne de hachage. |
| `clients/` | `client` (`WebClient`, `@KafkaListener`) | API Loki (502 `LOG_BACKEND_ERROR` sur panne ou code différent de 200) et consommateur Kafka `logs-audit`. |
| `repositories/` | `repository` | Seul SQL du service ; le rôle `svc_logs` n'a que INSERT et SELECT. |
| `security/` | configuration Spring Security | Rôle admin exigé (401/403 par `watchstore_common.security`) et masquage des données sensibles. |
| `core/` | `application.yml` + `@Configuration` | `Settings` : `LOKI_URL`, `KAFKA_BOOTSTRAP`, `AUDIT_TOPIC`, `MAX_RANGE_HOURS`, `MAX_LINES`, `JAEGER_URL`. |

Dossiers non créés : `models/` (lignes asyncpg converties en dictionnaires, table décrite en SQL), `exceptions/`
(format commun `ApiError` de `watchstore_common.errors`).

## 4. Fonctionnement technique et fonctionnel

- `_range(start, end)` : fin = maintenant, début = fin moins 1 h par défaut ; 422 `INVALID_RANGE` si la période dépasse
  `MAX_RANGE_HOURS` ou si début ≥ fin ; convertit en nanosecondes pour Loki.
- `loki_client.get(loki, path, params)` : panne réseau (`httpx.HTTPError`) ou code différent de 200 > 502
  `LOG_BACKEND_ERROR`. Utilisé par `_query`, `stats` et `services`.
- `_query()` : `GET /loki/api/v1/query_range`, `direction=backward`, limite min(`limit`, 500) ; chaque ligne reçoit les
  étiquettes du flux (`service`, `language`, `level`...) et passe par `mask()`.
- `audit_consumer.run()` : `AIOKafkaConsumer(group_id="logs-audit", enable_auto_commit=False, auto_offset_reset="earliest",
  isolation_level="read_committed")` ; une erreur > log `audit_consumer_retry`, pause 10 s, nouveau consommateur.
- `audit_service.append()` : `from_log_record` > masquage du `path` > `audit_repository.insert_chained` (transaction,
  verrou, dernier hash, INSERT `ON CONFLICT (source_key) DO NOTHING`).
- `audit_chain.verify()` : parcourt les lignes par `id` croissant ; s'arrête à la première où `prev_hash` ou `hash` ne
  correspond pas.

## 5. Flux de données et interactions

1. Recherche : `routers/logs.search` > `logql.build(LogFilter(...))` > `_range` > `_query` > `{query, count, took_ms, lines}`.
2. Trace : `by_trace()` > filtre `trace_id` seul > les `MAX_RANGE_HOURS` (24 h) précédant un instant lu une seule fois >
   tri croissant > `jaeger_url` (`JAEGER_URL` + `/trace/<id>`).
3. Audit : message Kafka > `audit_consumer.run` > `audit_service.append()` > `audit.events` ; lecture :
   `audit_service.list_entries()` (sans `details`), `verify_chain()` (avec `details` et hachages, `occurred_at` remis
   en ISO 8601 pour recalculer exactement le même JSON canonique).

## 6. Démarrage et exécution

Lancé par `docker compose up -d logs` (variables dans `../compose.yaml`). En local, depuis `services/logs-service` :
`uvicorn app.main:app --port 8000` avec `DATABASE_URL`, `LOKI_URL`, `KAFKA_BOOTSTRAP` et `JWT_PUBLIC_KEY_PATH`.

| Variable | Rôle | Défaut (`core/config.py`) |
|---|---|---|
| `LOKI_URL` | API Loki | `http://loki:3100` |
| `KAFKA_BOOTSTRAP` | Broker | `kafka:9092` |
| `AUDIT_TOPIC` | Topic consommé | `watchstore.audit.v1` |
| `MAX_RANGE_HOURS` | Période maximale | `24` |
| `MAX_LINES` | Lignes maximales | `500` |
| `JAEGER_URL` | Base du lien `jaeger_url` (compose : `http://localhost:${JAEGER_PORT}`) | `http://localhost:16686` |

## 7. Exemples pratiques

```python
from app.services import logql
logql.build(logql.LogFilter(services=["orders"], levels=["error"], category="audit"))
# '{project="watchstore", service=~"orders", level=~"error"} | json | category="audit"'
from app.security.masking import mask
mask("jean@gmail.com Bearer abc.def")   # '***@*** Bearer ***'
```

| Pour… | Ouvrir |
|---|---|
| Nouvelle route | `routers/` (après `contracts/openapi/logs.v1.yaml`), règle dans `services/` |
| Nouveau filtre | `services/logql.py` |
| Nouvelle donnée à masquer | `security/masking.py` |
| Comportement du consommateur (groupe, reprise) | `clients/audit_consumer.py` |

## 8. Guide de navigation et de maintenance

- Modifier `FIELDS` ou `canonical()` change le hachage : les entrées déjà écrites ne se vérifieraient plus.
- Le topic `watchstore.audit.v1` a une seule partition (`data/kafka/topics/topics.txt`) : condition de l'ordre de la chaîne.
- Logs : `docker compose logs -f logs` ; erreurs Loki : `docker compose logs loki`.

---
Liens : [README parent (services/logs-service)](../README.md)
