# Service logs (Python / FastAPI)

Point d'accès unique aux logs de **tout le système** et journal d'audit infalsifiable (ADR-020).
Chaîne complète : `docs/logging.md`.

## 1. Présentation et rôle

Le service Logs a deux responsabilités, toutes deux réservées au rôle `admin` :

1. **Recherche dans les logs** de tous les conteneurs (Python, PHP, Java, bases, Kafka, Traefik...), stockés dans Loki
   par Fluent Bit : recherche filtrée, vue d'une requête complète par `trace_id`, statistiques par service et niveau.
2. **Journal d'audit chaîné** : il consomme le topic Kafka `watchstore.audit.v1` (lignes de log `category=audit`
   recopiées par Fluent Bit) et range chaque événement dans `audit.events` avec une chaîne de hachage SHA-256.
   `GET /v1/audit/verify` prouve qu'aucune entrée n'a été modifiée ou supprimée.

Sécurité : l'utilisateur ne saisit jamais de LogQL (`app/services/logql.py` construit la requête depuis des filtres
validés) ; les données sensibles sont masquées deux fois (collecteur puis `app/security/masking.py`) ;
le rôle PostgreSQL du service n'a que INSERT et SELECT sur l'audit.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ALL["Tous les conteneurs<br/>(stdout JSON)"] -->|"pilote fluentd"| FB["Fluent Bit"]
  FB -->|"tous les logs"| LOKI[("Loki :3100")]
  FB -->|"category=audit"| K[["Kafka<br/>watchstore.audit.v1"]]
  FE["Front (onglets Logs, Audit)"] -->|"HTTP /v1/logs, /v1/audit"| T["Traefik :8080<br/>api-chain"]
  T --> L["logs :8000"]
  L -->|"HTTP query_range, query, label"| LOKI
  K -->|"consommateur logs-audit"| L
  L -->|"SQL INSERT / SELECT (svc_logs)"| PG[("PostgreSQL<br/>audit.events")]
  K --> LAKE["lake raw (archivage)"]
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Front via Traefik (`/v1/logs`, `/v1/audit`, middleware `api-chain`) | HTTP + JWT (admin) |
| Entrant | Kafka `watchstore.audit.v1`, groupe `logs-audit` (profil `stream`) | Kafka (aiokafka) |
| Sortant | Loki `http://loki:3100` | HTTP (API LogQL) |
| Sortant | PostgreSQL, schéma `audit` (appartient à `postgres` ; `svc_logs` a SELECT et INSERT seulement) | SQL (asyncpg) |
| Sortant | Ses propres logs > Fluent Bit ; traces > otel-collector ; `/metrics` > Prometheus | JSON, OTLP, HTTP |

## 3. Structure détaillée

```
services/logs-service/
├── README.md
├── compose.yaml
├── pyproject.toml
├── requirements.txt
├── app/
│   ├── __init__.py
│   ├── main.py             point d'entrée : application FastAPI, lifespan, inclusion des routers
│   ├── routers/            routes /v1/logs/* (logs.py) et /v1/audit* (audit.py)
│   ├── services/           logql.py (filtres validés > LogQL), log_search_service.py, audit_service.py, audit_chain.py
│   ├── clients/            loki_client.py (API Loki), audit_consumer.py (consommateur Kafka de l'audit)
│   ├── repositories/       audit_repository.py : SQL de audit.events
│   ├── security/           roles.py (rôle admin), masking.py (masquage des données sensibles)
│   ├── core/               config.py : variables d'environnement
│   └── schemas/            contract_models.py GÉNÉRÉ depuis contracts/openapi/logs.v1.yaml
└── tests/
    ├── test_logs_unit.py
    └── test_loki_routes.py
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : image `services/logs-service/Dockerfile`, `DATABASE_URL` (rôle `svc_logs`), `LOKI_URL`, `KAFKA_BOOTSTRAP`, routeur Traefik `PathPrefix(/v1/logs) || PathPrefix(/v1/audit)` avec `api-chain@file`, labels Prometheus. |
| `pyproject.toml` | **Config** de développement et pytest (non utilisé par l'image). |
| `requirements.txt` | uvicorn, aiokafka (le reste vient de `libs/python`). |
| `app/` | Code (voir [app/README.md](app/README.md)) ; **point d'entrée** `app/main.py`. |
| `app/schemas/contract_models.py` | **Généré**, comparé en CI, non importé. Ne pas modifier. |
| `tests/` | Tests unitaires des fonctions pures et des routes `/v1/logs/*` face à un Loki simulé (voir [tests/README.md](tests/README.md)). |

Dossiers non créés : `models/` (table `audit.events` décrite en SQL dans `data/databases/postgres/sql/`, lignes asyncpg converties en dictionnaires), `exceptions/` (seul le format commun `ApiError` de `watchstore_common.errors` est utilisé).

## 4. Fonctionnement technique et fonctionnel

| Route (admin) | Rôle |
|---|---|
| `GET /v1/logs/search` | Filtres `service` (répétable), `level` (répétable), `language`, `category`, `trace_id`, `text`, `start`, `end` (1 h par défaut, 24 h au plus), `limit` (200 par défaut, 500 au plus). Renvoie `{query, count, took_ms, lines}`. |
| `GET /v1/logs/trace/{trace_id}` | Tous les logs d'une requête sur 24 h, tous services et langages, dans l'ordre chronologique, avec `services` et `jaeger_url`. |
| `GET /v1/logs/stats?window_minutes=15` | Lignes par service et par niveau (1 à 1 440 min), critiques et erreurs en tête. |
| `GET /v1/logs/services` | Valeurs de l'étiquette `service` connues de Loki. |
| `GET /v1/audit?action=&user_sub=&limit=100` | Entrées du journal (500 au plus), plus récentes d'abord. |
| `GET /v1/audit/verify` | Recalcule toute la chaîne : `{valid, checked, broken_at_id}`. |

Mécanismes :

- **LogQL sûr** (`services/logql.py`) : sélecteur `{project="watchstore", service=~"...", level=~"...", language="..."}`, filtre
  texte `|= "..."` échappé, puis `| json | category="..." and trace_id="..."`. Listes fermées : niveaux `debug, info,
  warning, error, critical`, langages `python, php, java, typescript, infra`, catégories `app, access, audit, security`.
- **Masquage** (`security/masking.py`) appliqué à chaque ligne renvoyée et au chemin des entrées d'audit : emails (sauf
  `@watchstore.local`), `Bearer ...`, JWT, numéros de carte, valeurs `password`, `api_key`, `secret`, `refresh_token`.
- **Chaîne d'audit** (`services/audit_chain.py`, `services/audit_service.py`, `clients/audit_consumer.py`) : `hash = SHA-256(prev_hash + JSON canonique)`, premier
  `prev_hash` = 64 zéros ; verrou consultatif `pg_advisory_xact_lock` = un seul écrivain ; `source_key` (SHA-256 du message) UNIQUE =
  pas de doublon en cas de relecture ; offset Kafka validé **après** l'insertion.
- **Droits** (`data/databases/postgres/sql/09_audit.sql`) : `svc_logs` n'a ni UPDATE ni DELETE ni TRUNCATE sur `audit.events`.

Événements d'audit reçus aujourd'hui : `login_succeeded`, `login_failed`, `login_rate_limited`, `service_token_refused`,
`admin_*` (Auth) et `access_denied` (tout refus 401/403 des bibliothèques communes Python et PHP).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant S as Service (ex. auth)
  participant FB as Fluent Bit
  participant K as Kafka audit.v1
  participant L as Logs (audit_consumer.py)
  participant DB as audit.events
  S->>FB: {"msg":"login_failed","category":"audit",...}
  FB->>K: copie audit.* (acks=all, idempotent)
  K->>L: message (groupe logs-audit, read_committed)
  L->>DB: LOCK TABLE ; SELECT dernier hash
  L->>DB: INSERT ... prev_hash, hash ON CONFLICT (source_key) DO NOTHING
  L->>K: commit de l'offset
```

Recherche : front > Traefik > `main.search` > `logql.build` > Loki `query_range` (direction `backward`) > masquage > tri
décroissant > JSON.

## 6. Démarrage et exécution

Socle (`make up`) : la recherche fonctionne (Loki fait partie du socle). Le journal d'audit exige Kafka (`make up-stream`) ;
sans lui, le consommateur journalise `audit_consumer_retry` et réessaie toutes les 10 s.

```bash
docker compose up -d --build logs        # ou make restart s=logs
cd services/logs-service
pip install -e ../../libs/python/watchstore_common aiokafka pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q     # injection LogQL refusée, masquage, audit falsifié, Loki en panne > 502
```

| Variable | Rôle | Défaut |
|---|---|---|
| `DATABASE_URL` | `postgresql://svc_logs:${LOGS_DB_PWD}@postgres:5432/${POSTGRES_DB}` | (compose) |
| `LOGS_DB_PWD` | Mot de passe du rôle `svc_logs` | `CHANGE_ME` (`.env.example`) |
| `LOKI_URL` | API Loki | `http://loki:3100` |
| `KAFKA_BOOTSTRAP` | Broker Kafka | `kafka:9092` |
| `AUDIT_TOPIC` | Topic de l'audit (code) | `watchstore.audit.v1` |
| `MAX_RANGE_HOURS` / `MAX_LINES` | Garde-fous de recherche (code) | `24` / `500` |
| `JAEGER_URL` | Base du lien `jaeger_url` de la vue par trace (compose : `http://localhost:${JAEGER_PORT}`) | `http://localhost:16686` |
| `JWT_PUBLIC_KEY_PATH`, `OTLP_ENDPOINT`, `LOG_LEVEL`, `TZ` | Communs | `/run/secrets/jwt_public.pem`, `otel-collector:4317`, `INFO`, `Europe/Paris` |

## 7. Exemples pratiques

```bash
TOKEN=...   # jeton admin (POST /v1/auth/login)
curl -s -G localhost:8080/v1/logs/search -H "Authorization: Bearer $TOKEN" \
  --data-urlencode service=orders --data-urlencode level=error --data-urlencode text=DEPENDENCY_UNAVAILABLE
# {"query":"{project=\"watchstore\", service=~\"orders\", level=~\"error\"} |= \"DEPENDENCY_UNAVAILABLE\"","count":3,...}

curl -s localhost:8080/v1/logs/trace/4bf92f3577b34da6a3ce929d0e0e4736 -H "Authorization: Bearer $TOKEN"
curl -s "localhost:8080/v1/audit?action=login_failed&limit=10" -H "Authorization: Bearer $TOKEN"
curl -s localhost:8080/v1/audit/verify -H "Authorization: Bearer $TOKEN"
# {"valid":true,"checked":128,"broken_at_id":null}

# Filtre refusé : 422 {"code":"INVALID_FILTER","message":"service invalide",...}
curl -s -G localhost:8080/v1/logs/search -H "Authorization: Bearer $TOKEN" --data-urlencode 'service=orders"} |= "x'
```

```sql
-- Démonstration : le rôle du service ne peut pas effacer l'audit
SET ROLE svc_logs; DELETE FROM audit.events;   -- ERROR: permission denied for table events
```

| Pour… | Ouvrir |
|---|---|
| Ajouter un filtre de recherche | `app/services/logql.py` puis `app/services/log_search_service.py` et `app/routers/logs.py` (`search`) et le contrat `contracts/openapi/logs.v1.yaml` |
| Masquer un nouveau type de donnée | `app/security/masking.py` et `observability/fluent-bit/normalize.lua` |
| Changer les champs hachés de l'audit | `app/services/audit_chain.py` (`FIELDS`) : casse la vérification des entrées existantes |

## 8. Guide de navigation et de maintenance

- **Logs du service** : `make logs s=logs`, Loki `{service="logs"}`. Messages utiles : `audit_consumer_started`,
  `audit_consumer_retry`.
- **Audit vide** : profil `stream` arrêté, ou Fluent Bit démarré avant Kafka (la sortie Kafka réessaie) ; vérifier
  `docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092
  --topic watchstore.audit.v1 --from-beginning --max-messages 5`.
- **`verify` renvoie `valid: false`** : une ligne a été modifiée par un superutilisateur ; `broken_at_id` indique la première
  entrée incohérente.
- **502 `LOG_BACKEND_ERROR`** : Loki injoignable ou en erreur (`docker compose logs loki`) ; toutes les routes
  `/v1/logs/*` (`search`, `trace`, `stats`, `services`) passent par `_loki()` et renvoient ce code au format commun.
- Le lien `jaeger_url` part de `JAEGER_URL` (compose : `http://localhost:${JAEGER_PORT}`) : changer `JAEGER_PORT` dans
  `.env` suffit.
- Ne jamais ajouter de champ texte libre traduit tel quel en LogQL : passer par une liste fermée ou un échappement.

---
Liens : [README parent (services)](../README.md) · [app/](app/README.md) · [tests/](tests/README.md)
