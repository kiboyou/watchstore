# scripts/ : initialisation de l'environnement et ajout d'un service

## 1. Présentation et rôle

Deux scripts Bash appelés par le `Makefile`, qui écrivent des fichiers du dépôt ou de l'environnement local.
Ils ne démarrent aucun conteneur.

| Script | Cible make | Rôle |
|---|---|---|
| `init-env.sh` | `make init` (prérequis de `config`, `up`, `up-*`) | Crée `.env` avec des secrets aléatoires, les clés JWT et `secrets/connect.properties` |
| `new-service.sh` | `make new-service NAME=... LANG=... ROUTE=... [DB=nodb]` | Crée un microservice depuis un modèle et le branche dans Compose |

Ils fonctionnent sous Linux, macOS (sed BSD géré), WSL et Git Bash.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["Makefile"] --> INIT["init-env.sh"]
  MK --> NS["new-service.sh"]
  PC[".pre-commit-config.yaml<br/>CI log-pipeline"] --> INIT
  EX[".env.example"] --> INIT
  INIT --> ENV[".env"]
  INIT --> SEC["secrets/<br/>jwt_*.pem, connect.properties"]
  TPL["scripts/templates/<br/>python, php, compose.template.yaml"] --> NS
  NS --> SVC["services/&lt;nom&gt;/"]
  NS --> CMP["docker-compose.yml<br/>(ligne include)"]
  NS --> EX
  NS --> ENV
```

Entrées : `.env.example`, `scripts/templates/`. Sorties : fichiers locaux (`.env`, `secrets/`) et fichiers du
dépôt (`services/<nom>-service/`, `docker-compose.yml`, `.env.example`). Protocole : uniquement des fichiers.

## 3. Structure détaillée

```
scripts/
├── README.md
├── init-env.sh       point d'entrée de make init
└── new-service.sh    point d'entrée de make new-service
```

| Fichier | Rôle |
|---|---|
| `init-env.sh` | Remplace chaque `CHANGE_ME` des lignes `CLE=valeur` de `.env.example` par `openssl rand -hex 16`, écrit `.env` (chmod 600) ou, s'il existe, y ajoute seulement les clés de `.env.example` qui lui manquent ; génère `secrets/jwt_private.pem` (RSA 2048, chmod 600) et `jwt_public.pem` ; réécrit `secrets/connect.properties` (`CDC_DB_PWD`, `MONGO_CDC_PWD`). Message d'aide si `.env.example` manque (fichier caché oublié à la copie). |
| `new-service.sh` | Valide nom (`^[a-z][a-z0-9-]{1,30}$`), langage (`python` ou `php`) et route (`^/v[0-9]+/...`) ; crée `services/<nom>-service/` (le conteneur garde le nom `<nom>`) ; copie `scripts/templates/<langage>/` (sans écraser : code en couches et `Dockerfile`) ; génère `services/<nom>-service/compose.yaml` depuis `scripts/templates/compose.template.yaml` ; insère la ligne `include` dans `docker-compose.yml` ; avec `db`, ajoute le schéma à `PG_SERVICE_SCHEMAS`, `<NOM>_DB_PWD` dans `.env.example` et `.env`, et `<NOM>_DB_PWD: ${<NOM>_DB_PWD}` à l'environnement du conteneur `postgres` (`data/databases/compose.yaml`). |

## 4. Fonctionnement technique et fonctionnel

**init-env.sh**
- Idempotent : si `.env` existe, aucune valeur n'est modifiée ; seules les clés de `.env.example` absentes de `.env`
  (variable ajoutée après sa création, ex. `SHOP_DB_PWD`) sont ajoutées en fin de fichier, sous un commentaire daté :
  secret aléatoire si la valeur d'exemple est `CHANGE_ME`, valeur de `.env.example` sinon. Un nom de
  `PG_SERVICE_SCHEMAS` de `.env.example` absent de la liste du `.env` est seulement signalé (`ATTENTION : ...`),
  la liste existante n'étant jamais réécrite. Si `secrets/jwt_private.pem` existe, les clés ne sont pas
  régénérées. `connect.properties`, lui, est toujours réécrit à partir du `.env` (`set -a; source .env`).
- Seules les lignes de valeur sont transformées : un commentaire qui cite `CHANGE_ME` reste intact.

**new-service.sh**
- Remplacements dans le modèle compose : `__NAME__`, `__LANG__`, `__LANG_LABEL__`, `__DB__`, `__DBUPPER__`,
  `__ROUTE_RULE__` (→ ``PathPrefix(`/v1/...`)``). Les lignes terminées par `# @db` sont supprimées si `nodb`,
  sinon le marqueur est retiré.
- Dans le code copié (`*.py`, `*.php`, `*.md`) : `__NAME__` et `__ROUTE__`.
- Repères utilisés (à ne pas supprimer) : `# new-service: insérer ici` dans `docker-compose.yml`,
  `# new-service-env:` dans `.env.example` (et `.env`), `# new-service-pg-env:` dans l'environnement du service
  `postgres` de `data/databases/compose.yaml` (sans cette transmission, l'init d'un volume neuf s'arrête sur
  « Mot de passe <NOM>_DB_PWD absent du .env »).
- Le nom avec tirets devient un nom de schéma avec soulignés (`my-svc` → `my_svc`, `MY_SVC_DB_PWD`).
- Refuse d'écraser un `services/<nom>-service/compose.yaml` existant.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant D as Développeur
  participant M as make
  participant S as new-service.sh
  participant F as Fichiers du dépôt
  D->>M: make new-service NAME=search LANG=python ROUTE=/v1/search
  M->>S: search python /v1/search db
  S->>F: copie scripts/templates/python → services/search-service/
  S->>F: compose.template.yaml → services/search-service/compose.yaml
  S->>F: include dans docker-compose.yml (avant le repère)
  S->>F: PG_SERVICE_SCHEMAS += search ; SEARCH_DB_PWD dans .env.example et .env
  S->>F: SEARCH_DB_PWD transmis au conteneur postgres (data/databases/compose.yaml)
  S-->>D: « make db-add-schema NAME=search » si la base existe déjà
```

## 6. Démarrage et exécution

Prérequis : `bash`, `openssl`, `awk`, `sed`.

| Variable | Rôle | Défaut |
|---|---|---|
| `CHANGE_ME` (valeur) | Marqueur remplacé par un secret aléatoire par `init-env.sh` | dans `.env.example` |
| `PG_SERVICE_SCHEMAS` | Liste des schémas PostgreSQL, complétée par `new-service.sh` | `"orders inventory payments auth analytics logs shop"` |
| `<NOM>_DB_PWD` | Mot de passe du rôle `svc_<nom>`, ajouté par `new-service.sh` | `CHANGE_ME` (`.env.example`), aléatoire (`.env`) |
| `CDC_DB_PWD`, `MONGO_CDC_PWD` | Copiés dans `secrets/connect.properties` | `CHANGE_ME` |

```bash
make init                                                    # ou : bash scripts/init-env.sh
make new-service NAME=search LANG=python ROUTE=/v1/search    # avec schéma PostgreSQL
make new-service NAME=notifs LANG=php ROUTE=/v1/notifs DB=nodb
make config && docker compose up -d --build search
```

## 7. Exemples pratiques

```bash
$ make init
.env créé avec des secrets aléatoires.
Clés JWT générées dans secrets/.

$ make init            # deuxième appel
.env existe déjà et est complet : rien n'est modifié (supprimez-le pour le régénérer).

$ make init            # après l'ajout de SHOP_DB_PWD à .env.example
.env complété (valeurs existantes conservées) : SHOP_DB_PWD
Base PostgreSQL déjà initialisée ? Un nouveau <NOM>_DB_PWD exige make db-add-schema NAME=<nom> (ou make reset).

$ make new-service NAME=search LANG=python ROUTE=/v1/search
Base déjà initialisée ? Créer le schéma sans tout effacer : make db-add-schema NAME=search
Service search créé dans services/search-service. Vérifier : make config ; démarrer : docker compose up -d --build search
À faire ensuite : contrat contracts/openapi/search.v1.yaml, .github/CODEOWNERS, matrice des droits.
```

Quel fichier ouvrir pour… : changer le modèle d'un nouveau service → `scripts/templates/` ; changer la longueur
des secrets → `init-env.sh` (`openssl rand -hex 16`) ; créer le schéma sur une base existante →
`data/databases/postgres/add-schema.sh`.

## 8. Guide de navigation et de maintenance

- Ajouter un secret de type fichier : le générer dans `init-env.sh` sous `secrets/` et le monter `:ro` dans le compose.
- Ajouter une variable secrète : l'écrire dans `.env.example` avec `CHANGE_ME` ; `init-env.sh` la remplit seul,
  pour un `.env` neuf comme pour un `.env` existant (complété au prochain `make init`, donc aussi `make up`).
- Après `new-service.sh` : déposer le contrat `contracts/openapi/<nom>.v1.yaml`, ajouter le dossier à
  `.github/CODEOWNERS`, à la matrice `docs/security/rbac_matrix.md` et, pour la CI, aux filtres et matrices de
  `.github/workflows/ci.yml` (non fait par le script).
- Piège : un `.env` copié sans `.env.example` (fichier caché) fait échouer `init-env.sh` avec un message explicite.

---
Liens : [README parent](../README.md) · [secrets/](../secrets/README.md) · [templates/](templates/README.md)
