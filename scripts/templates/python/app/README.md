# app : code du service __NAME__

> Modèle copié par `make new-service` depuis `scripts/templates/python/app/` ; les marqueurs de nom sont remplacés.

## 1. Présentation et rôle

Paquet Python `app`, chargé par uvicorn (`app.main:app`, port 8000) dans l'image construite par le `Dockerfile` du
service, qui copie ce dossier dans `/srv/app`. Le code est rangé **en couches**, comme dans les autres services. Au
départ, seules les couches `core` et `routers` contiennent du code : le strict nécessaire pour que le service soit
sain, observable et journalisé (`/healthz`, `/metrics` et des logs JSON).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  IMG["Dockerfile du service<br/>CMD uvicorn app.main:app"] --> MAIN["main.py"]
  MAIN --> CORE["core/logging.py<br/>logs JSON"]
  MAIN --> RT["routers/health.py<br/>GET /healthz"]
  RT -->|"HEALTHCHECK"| HC["image"]
  MAIN -->|"GET /metrics"| P["Prometheus"]
  CORE -->|"stdout JSON"| FB["Fluent Bit"]
```

## 3. Structure détaillée

```
app/
├── README.md
├── __init__.py
├── main.py              point d'entrée : application FastAPI, /metrics, routers
├── core/
│   ├── __init__.py
│   └── logging.py       JsonFormatter, setup_logging()
├── routers/
│   ├── __init__.py
│   └── health.py        GET /healthz
├── schemas/__init__.py       (vide) objets d'entrée et de sortie ; contract_models.py généré ici (make gen)
├── services/__init__.py      (vide) règles métier
└── repositories/__init__.py  (vide) accès aux données
```

| Couche | Équivalent Spring Boot / Node.js | Rôle |
|---|---|---|
| `routers/` | controller / controllers | routes HTTP ; une route appelle un service |
| `schemas/` | dto / dto | objets d'entrée et de sortie |
| `services/` | service / services | règles métier |
| `repositories/` | repository / repositories | accès aux données |
| `core/` | | configuration, logs |

Ajouter `clients/` (appels à d'autres services), `models/`, `security/` ou `exceptions/` seulement s'ils servent,
comme dans `services/orders-service/app`.

## 4. Fonctionnement technique et fonctionnel

- `core/logging.py` : `JsonFormatter` écrit `{ts, level, service, language: "python", category: "app", msg}`,
  sous-ensemble du format `contracts/logs/log_record.schema.json` ; `setup_logging()` remplace les handlers
  (`force=True`), niveau lu dans `LOG_LEVEL`.
- `main.py` : `Instrumentator(excluded_handlers=["/healthz", "/metrics"])` publie `http_requests_total` et
  `http_request_duration_seconds` sur `/metrics`, puis `app.include_router(health.router)`.
- `routers/health.py` : `/healthz` renvoie `{"status": "ok", "service": SERVICE}` ; `SERVICE` vient de `SERVICE_NAME`.

## 5. Flux de données et interactions

Démarrage : import de `main.py` > configuration des logs > création de l'application > log `service_started`.
Requête : uvicorn > FastAPI > instrumentation > router (`/healthz`) ou 404.

## 6. Démarrage et exécution

```bash
docker compose up -d --build __NAME__
# en local, depuis le dossier du service :
pip install -r requirements.txt && uvicorn app.main:app --port 8000
```

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | Nom du service | `__NAME__` |
| `LOG_LEVEL` | Niveau de log | `INFO` |

## 7. Exemples pratiques

```bash
curl -s localhost:8000/healthz      # {"status":"ok","service":"__NAME__"}
curl -s localhost:8000/metrics | grep http_requests_total
```

Remplacement recommandé du code de départ :

```python
from watchstore_common.app_factory import BaseServiceSettings, create_app

class Settings(BaseServiceSettings):
    service_name: str = "__NAME__"

app = create_app(Settings(), title="WatchStore __NAME__ API")   # /healthz, /metrics, logs, traces, JWT
```

## 8. Guide de navigation et de maintenance

- En passant à `create_app`, supprimer `core/logging.py`, `routers/health.py` et l'instrumentation locale (sinon
  `/metrics` et `/healthz` sont déclarés deux fois).
- Ajouter `core/config.py` (variables) et `core/database.py` (pool SQL), comme dans `services/orders-service/app`.
- Logs : `docker compose logs -f __NAME__`.

---
Liens : [README parent](../README.md)
