# scripts/templates : modèles de microservice pour `make new-service`

## 1. Présentation et rôle

Ce dossier contient le **code de départ** et le **fichier Compose type** d'un nouveau microservice. Il n'est
jamais lancé tel quel : `scripts/new-service.sh` (appelé par `make new-service`) le recopie dans
`services/<nom>-service/` en remplaçant des jetons (`__NAME__`, `__DIR__`, `__ROUTE__`, `__DB__`…). Le service
Docker (et nom d'hôte) garde le nom court `<nom>`.

Le service généré obtient d'office, sans modifier aucun autre fichier :

- une route publique `PathPrefix(<route>)` derrière Traefik, protégée par la chaîne `api-chain@file`
  (limitation de débit et ForwardAuth vers Auth) ;
- la collecte de ses métriques par Prometheus (labels `prometheus.scrape` / `prometheus.port`) ;
- la collecte de ses logs par Fluent Bit (pilote `fluentd`, tag `docker.<conteneur>`) ;
- la clé publique JWT montée en lecture seule, et, avec une base, son schéma PostgreSQL et son rôle `svc_<nom>`.

Le modèle ne contient **rien de métier** : un `/healthz`, un `/metrics` et un log JSON au format
`contracts/logs/`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["make new-service<br/>NAME LANG ROUTE [DB]"] --> SH["scripts/new-service.sh"]
  T1["scripts/templates/python/"] -->|"cp -Rn"| SH
  T2["scripts/templates/php/"] -->|"cp -Rn"| SH
  T3["compose.template.yaml"] -->|"sed (jetons)"| SH
  SH --> SVC["services/&lt;nom&gt;-service/<br/>code en couches, Dockerfile, compose.yaml"]
  SH -->|"ligne d'inclusion"| ROOT["docker-compose.yml (racine)"]
  SH -->|"PG_SERVICE_SCHEMAS + &lt;NOM&gt;_DB_PWD"| ENV[".env.example / .env"]
  SVC -->|"build"| IMG["services/&lt;nom&gt;-service/Dockerfile"]
  SVC -->|"labels"| TR["Traefik"] & PR["Prometheus"]
  SVC -->|"logs"| FB["Fluent Bit → Loki"]
```

| Sens | Composant | Relation |
|---|---|---|
| Entrant | `scripts/new-service.sh` | Seul lecteur du dossier. |
| Sortant (à l'exécution du service généré) | `Dockerfile` copié depuis `python/` ou `php/` | Image construite pour le service (même recette que `services/orders-service` ou `services/catalog-service`). |
| Sortant | Traefik, Prometheus, Fluent Bit, PostgreSQL, Auth (clé publique) | Branchés par labels et variables du `compose.yaml` généré. |

## 3. Structure détaillée

```
scripts/templates/
├── README.md               ce fichier
├── compose.template.yaml   compose type d'un service (jetons + lignes « # @db »)
├── python/                 code de départ Python / FastAPI       → python/README.md
│   ├── README.md           devient services/<nom>-service/README.md
│   ├── Dockerfile          image du service (Python slim, libs/python, uvicorn)
│   ├── requirements.txt
│   └── app/
│       ├── README.md
│       ├── __init__.py
│       ├── main.py         assemble les couches : /metrics, log JSON
│       ├── core/           logging.py : logs JSON au format commun
│       ├── routers/        health.py : GET /healthz
│       ├── schemas/  services/  repositories/   couches vides, à remplir
└── php/                    code de départ PHP / FrankenPHP       → php/README.md
    ├── README.md           devient services/<nom>-service/README.md
    ├── Dockerfile          image du service (FrankenPHP)
    └── public/
        ├── README.md
        └── index.php       /healthz, /metrics, 404 sinon
```

| Fichier | Rôle |
|---|---|
| `compose.template.yaml` | Compose du futur service : build depuis `services/__DIR__/Dockerfile` (`SERVICE_DIR=services/__DIR__`), image `watchstore/__NAME__:dev`, logs `fluentd`, dépendances `fluent-bit` et `postgres` (`# @db`), variables (`SERVICE_NAME`, `DATABASE_URL`, `JWT_PUBLIC_KEY_PATH`, `OTLP_ENDPOINT`, `AUTH_URL`…), labels Traefik et Prometheus. |
| `python/` | Modèle Python : voir [python/README.md](python/README.md). |
| `php/` | Modèle PHP : voir [php/README.md](php/README.md). |

Jetons remplacés par `new-service.sh` :

| Jeton | Remplacé par | Où |
|---|---|---|
| `__NAME__` | nom du service et du conteneur (`search`) | compose, `.py`, `.php`, `.md`, `Dockerfile` |
| `__DIR__` | dossier du service (`search-service`) | compose, `.py`, `.php`, `.md`, `Dockerfile` |
| `__ROUTE__` | route publique (`/v1/search`) | `.py`, `.php`, `.md` |
| `__ROUTE_RULE__` | ``PathPrefix(`/v1/search`)`` | compose |
| `__LANG__` / `__LANG_LABEL__` | `python` / « Python / FastAPI » (ou `php` / « PHP / Symfony ») | compose |
| `__DB__` / `__DBUPPER__` | nom avec `_` à la place de `-` (`search` / `SEARCH`) | compose |
| `# @db` (fin de ligne) | supprimé avec `DB=db` (défaut) ; **la ligne entière** est supprimée avec `DB=nodb` | compose |

## 4. Fonctionnement technique

1. Validation des arguments : nom `^[a-z][a-z0-9-]{1,30}$`, langage `python|php`, route `^/v[0-9]+/…`,
   refus si `services/<nom>-service/compose.yaml` existe déjà.
2. `cp -Rn scripts/templates/<langage>/. services/<nom>-service/` : copie **sans écraser** les fichiers existants
   (dont le `Dockerfile`).
3. `compose.template.yaml` → `services/<nom>-service/compose.yaml` avec substitution des jetons, puis traitement des
   lignes `# @db`.
4. Substitution de `__NAME__`, `__DIR__` et `__ROUTE__` dans les `.py`, `.php`, `.md` et le `Dockerfile` copiés.
5. Ajout de la ligne d'inclusion avant le repère `# new-service: insérer ici` de `docker-compose.yml`.
6. Avec base : ajout du nom à `PG_SERVICE_SCHEMAS` et d'une ligne `<NOM>_DB_PWD=` avant le repère
   `# new-service-env:` dans `.env.example` (`CHANGE_ME`) et `.env` (secret aléatoire `openssl rand -hex 16`).

Le schéma n'est créé qu'au **premier** démarrage de PostgreSQL (`data/databases/postgres/init`). Sur une base déjà
initialisée : `make db-add-schema NAME=<nom>` (`data/databases/postgres/add-schema.sh`).

## 5. Flux de données

```mermaid
sequenceDiagram
  participant Dev as Développeur
  participant SH as new-service.sh
  participant T as scripts/templates
  participant S as services/<nom>-service
  participant DC as docker compose
  Dev->>SH: make new-service NAME=search LANG=python ROUTE=/v1/search
  SH->>T: lit python/ et compose.template.yaml
  SH->>S: copie + substitution des jetons
  SH->>SH: docker-compose.yml (inclusion), .env.example/.env (schéma, mot de passe)
  Dev->>DC: docker compose up -d --build search
  DC->>S: build services/search-service/Dockerfile, démarrage :8000
  Note over S: Traefik route /v1/search, Prometheus scrape /metrics,<br/>Fluent Bit collecte les logs JSON
```

## 6. Démarrage et exécution

Prérequis : bash (Linux, macOS, WSL, Git Bash), `sed`, `awk`, `openssl`, Docker Compose v2.20+.

```bash
make new-service NAME=search LANG=python ROUTE=/v1/search           # avec schéma PostgreSQL
make new-service NAME=notifs LANG=php    ROUTE=/v1/notifs DB=nodb   # sans base
make config                                                         # vérifie la configuration
docker compose up -d --build search
make db-add-schema NAME=search                                      # si PostgreSQL était déjà initialisé
```

Variables utilisées par le compose généré (toutes dans `.env.example`) : `PYTHON_VERSION`,
`PHP_FRANKENPHP_VERSION`, `LOG_LEVEL`, `TZ`, `POSTGRES_DB`, `<NOM>_DB_PWD`, `OTLP_ENDPOINT`, `AUTH_URL`,
`FLUENT_BIT_PORT`.

## 7. Exemples pratiques

```bash
$ make new-service NAME=search LANG=python ROUTE=/v1/search
Base déjà initialisée ? Créer le schéma sans tout effacer : make db-add-schema NAME=search
Service search créé dans services/search-service. Vérifier : make config ; démarrer : docker compose up -d --build search
À faire ensuite : contrat contracts/openapi/search.v1.yaml, .github/CODEOWNERS, matrice des droits.

$ docker compose up -d --build search
$ docker compose exec search curl -s localhost:8000/healthz      # {"status":"ok"}
$ curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/v1/search   # 401 sans jeton (ForwardAuth)
```

| Besoin | Fichier |
|---|---|
| Changer ce que reçoit **tout** nouveau service (labels, variables, dépendances) | `compose.template.yaml` |
| Changer le code de départ Python | `python/app/` (couches), `python/requirements.txt`, `python/Dockerfile` |
| Changer le code de départ PHP | `php/public/index.php` |
| Changer la copie / les substitutions | `scripts/new-service.sh` |

## 8. Guide de maintenance

- Un nouveau jeton doit être ajouté **à la fois** dans le modèle et dans les `sed` de `new-service.sh`
  (le script ne substitue `__NAME__`, `__DIR__` et `__ROUTE__` que dans les `.py`, `.php`, `.md` et `Dockerfile`).
- Une ligne propre aux services avec base se termine par `   # @db` (trois espaces), sinon elle n'est pas traitée.
- Les README du modèle deviennent ceux du service : ils doivent rester justes après substitution.
- Les services existants ne sont **pas** mis à jour quand on change le modèle : reporter la modification à la main.
- Problème au démarrage du service généré : `docker compose logs <nom>`, `make config`, et Grafana/Loki
  (`{container="<nom>"}`) si le profil `obs` tourne.
- Après génération, penser au contrat `contracts/openapi/<nom>.v1.yaml`, à `.github/CODEOWNERS` et à
  `docs/security/rbac_matrix.md`.

Liens : [README parent](../README.md) · [python/](python/README.md) · [php/](php/README.md) ·
[scripts/](../../scripts/README.md) · [services/](../../services/README.md)
