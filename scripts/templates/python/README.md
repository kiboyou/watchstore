# Service __NAME__ (Python / FastAPI)

Créé par `make new-service`. À compléter : contrat dans `contracts/openapi/__NAME__.v1.yaml`,
code dans `app/`, tests dans `tests/`, dépendances dans `requirements.txt`.

Route publique via la gateway : `__ROUTE__` (voir `compose.yaml`).

> Ce fichier est un **modèle** : il vit dans `scripts/templates/python/` et `scripts/new-service.sh` le copie dans
> `services/<nom>-service/` en remplaçant les marqueurs de nom et de route. Le texte ci-dessous décrit donc à la fois le modèle
> et le service tel qu'il est juste après sa création.

## 1. Présentation et rôle

Service __NAME__ : code de départ d'un microservice Python. Il ne fait encore rien de métier, mais respecte déjà
toutes les conventions du dépôt, pour que la pile démarre dès le premier jour :

- écoute sur le port 8000 (uvicorn, image construite par son `Dockerfile`) ;
- `GET /healthz` (utilisé par le `HEALTHCHECK` de l'image) et `GET /metrics` (collecté par Prometheus) ;
- logs JSON au format `contracts/logs/` sur la sortie standard (collectés par Fluent Bit puis Loki) ;
- route publique `__ROUTE__` derrière Traefik, protégée par le middleware `api-chain` (limitation de débit + jeton vérifié par Auth).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik :8080<br/>api-chain"] -->|"HTTP __ROUTE__"| S["Service __NAME__ :8000"]
  T -.->|"ForwardAuth"| A["auth"]
  P["Prometheus (profil obs)"] -->|"GET /metrics"| S
  S -->|"stdout JSON, pilote fluentd"| FB["Fluent Bit"] --> L[("Loki")]
  S -.->|"si DB : schéma dédié"| PG[("PostgreSQL")]
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Traefik (labels du `compose.yaml` généré) | HTTP |
| Entrant | Prometheus (`prometheus.scrape=true`, port 8000) | HTTP |
| Sortant | Fluent Bit (pilote Docker `fluentd`) | logs JSON |
| Sortant (si créé avec base) | PostgreSQL, `DATABASE_URL` vers le rôle `svc_<nom>` | SQL (non utilisé par le code de départ) |

## 3. Structure détaillée

Dans le modèle `scripts/templates/python/` :

```
python/
├── README.md          ce fichier (copié et personnalisé)
├── requirements.txt   dépendances de départ
└── app/
    ├── README.md
    ├── __init__.py
    ├── main.py        point d'entrée : assemble les couches, /metrics
    ├── core/          logging.py : logs JSON
    ├── routers/       health.py : GET /healthz
    ├── schemas/       (vide) objets d'entrée et de sortie
    ├── services/      (vide) règles métier
    └── repositories/  (vide) accès aux données
```

Après `make new-service`, dans `services/<nom>-service/` : les mêmes fichiers (dont `Dockerfile`), plus `compose.yaml` (généré depuis
`scripts/templates/compose.template.yaml`) et un dossier `tests/` vide.

| Fichier / dossier | Rôle |
|---|---|
| `README.md` | Documentation du service ; les marqueurs de nom et de route sont remplacés à la copie. |
| `requirements.txt` | Dépendances installées par l'image (FastAPI, uvicorn, instrumentateur Prometheus, pydantic-settings, asyncpg, httpx, PyJWT), copié tel quel. |
| `Dockerfile` | Image du service : Python slim, `libs/python`, `requirements.txt`, `app/`, `contracts/`, uvicorn sur 8000 (même recette que `services/orders-service/Dockerfile`). |
| `app/` | Code rangé en couches ; **point d'entrée** `app/main.py` (voir [app/README.md](app/README.md)). |
| `compose.yaml` (généré) | **Démarrage** : image, variables, clé publique, labels Traefik et Prometheus ; lignes `# @db` gardées ou retirées selon `DB`. |
| `tests/` (généré, vide) | Emplacement des tests pytest. |

## 4. Fonctionnement technique et fonctionnel

`scripts/new-service.sh <nom> python <route> [db|nodb]` (appelé par `make new-service`) :

1. valide le nom (`^[a-z][a-z0-9-]{1,30}$`) et la route (`^/v[0-9]+/[a-z0-9/-]+$`) ;
2. copie ce modèle sans écraser un fichier existant (`cp -Rn`) et crée `tests/` ;
3. remplace les marqueurs dans les `*.py`, `*.php` et `*.md` (pas dans `requirements.txt`) ;
4. écrit `compose.yaml` depuis `scripts/templates/compose.template.yaml` et l'inclut dans `docker-compose.yml` ;
5. avec `db` : ajoute le nom à `PG_SERVICE_SCHEMAS` et une variable `<NOM>_DB_PWD` dans `.env.example` (`CHANGE_ME`)
   et `.env` (valeur aléatoire).

Le code de départ (`app/main.py`, `app/core/logging.py`) n'utilise pas la bibliothèque commune : il définit son propre formateur JSON et
expose `/metrics` avec `prometheus-fastapi-instrumentator`. Pour la vraie implémentation, passer à
`watchstore_common.app_factory.create_app` (JWT, erreurs `{code, message, trace_id}`, traces), comme les 6 services Python.

## 5. Flux de données et interactions

Requête `__ROUTE__...` > Traefik (rate-limit, ForwardAuth) > service :8000. Le code de départ ne répond que sur
`/healthz` et `/metrics` (et `/docs`, `/openapi.json` de FastAPI) : toute autre route renvoie 404 tant que rien n'est codé.
Au démarrage, une ligne `{"msg": "service_started", ...}` part vers Fluent Bit.

## 6. Démarrage et exécution

```bash
make new-service NAME=__NAME__ LANG=python ROUTE=__ROUTE__     # déjà fait si vous lisez ce fichier dans services/
make db-add-schema NAME=<nom_avec_underscores>                  # si PostgreSQL était déjà initialisé
make config && docker compose up -d --build __NAME__
docker compose logs -f __NAME__
```

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | Nom dans les logs et `/healthz` | `__NAME__` |
| `LOG_LEVEL` | Niveau de log | `INFO` |
| `DATABASE_URL` | Base (si créé avec `db`) | `postgresql://svc_<nom>:${<NOM>_DB_PWD}@postgres:5432/${POSTGRES_DB}` |
| `JWT_PUBLIC_KEY_PATH`, `OTLP_ENDPOINT`, `AUTH_URL`, `TZ` | Fournies par le `compose.yaml` généré, pour le vrai code | `.env.example` |

## 7. Exemples pratiques

```bash
docker compose exec __NAME__ curl -s localhost:8000/healthz
# {"status":"ok","service":"__NAME__"}
docker compose exec __NAME__ curl -s localhost:8000/metrics | head
```

| Pour… | Ouvrir |
|---|---|
| Écrire les routes | `app/routers/` (puis `app.include_router` dans `app/main.py`) |
| Ajouter une dépendance | `requirements.txt` puis `docker compose up -d --build __NAME__` |
| Documenter l'API (Swagger UI) | `contracts/openapi/__NAME__.v1.yaml` |

## 8. Guide de navigation et de maintenance

- Étapes suivantes affichées par le script : contrat `contracts/openapi/<nom>.v1.yaml`, `.github/CODEOWNERS`, matrice
  des droits `docs/security/rbac_matrix.md` ; ajouter le service à la matrice de la CI (`.github/workflows/ci.yml`) et
  à la boucle de `make test`.
- Un topic Kafka : une ligne dans `data/kafka/topics/topics.txt`. Des événements : table `outbox` + `write_outbox`.
- Logs : `docker compose logs <nom>`, Loki `{service="<nom>"}`.
- Erreur « compose.yaml existe déjà » : le script refuse d'écraser un service existant.
- Modifier ce modèle (dans `scripts/templates/python/`) n'a d'effet que sur les services créés **ensuite**.

---
Liens : [README parent](../README.md) (`scripts/templates/` dans le modèle, `services/` une fois copié) · [app/](app/README.md)
