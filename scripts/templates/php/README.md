# Service __NAME__ (PHP / Symfony)

Créé par `make new-service`. Tant qu'il n'y a pas de `composer.json`, l'image sert `public/index.php`
(qui répond déjà à /healthz et /metrics). Ajouter ensuite le projet Symfony dans ce dossier.

Route publique via la gateway : `__ROUTE__` (voir `compose.yaml`).

> Ce fichier est à la fois la documentation du **modèle** `scripts/templates/php` et le README de départ de
> chaque service PHP généré : `scripts/new-service.sh` copie tout le dossier du modèle dans
> `services/__DIR__/` puis remplace, dans les fichiers `.php` et `.md`, le nom et la route du service.

## 1. Présentation et rôle

Squelette minimal d'un microservice PHP de WatchStore. Il ne contient aucun code métier mais respecte
déjà les conventions du monorepo : écoute sur le port 8000, `GET /healthz`, `GET /metrics`, une ligne de
log JSON par requête au format commun (`contracts/logs/log_record.schema.json`), réponse 404 au format
d'erreur commun `{code, message, trace_id}` pour toute autre route.

Le service généré obtient sans autre modification : sa route publique protégée par jeton (Traefik,
middleware `api-chain`), la collecte de ses métriques (Prometheus), de ses logs (Fluent Bit, Loki) et,
avec l'option `db`, un schéma PostgreSQL et un rôle `svc_<nom>`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["make new-service<br/>NAME=… LANG=php ROUTE=…"] --> SCRIPT["scripts/new-service.sh"]
  SCRIPT -->|"cp -Rn + substitution"| SVC["services/__DIR__/<br/>README.md, Dockerfile, public/index.php"]
  SCRIPT -->|"compose.template.yaml"| COMPOSE["services/__DIR__/compose.yaml"]
  SCRIPT -->|"ligne include"| ROOT["docker-compose.yml"]
  COMPOSE -->|"build"| IMG["services/__DIR__/Dockerfile<br/>FrankenPHP :8000"]
  T["Traefik __ROUTE__<br/>ForwardAuth → auth"] -->|"HTTP"| SVC
  P["Prometheus"] -->|"GET /metrics"| SVC
  SVC -->|"stdout JSON (pilote fluentd)"| FB["Fluent Bit → Loki"]
```

Entrant : Traefik (préfixe `__ROUTE__`), Prometheus, healthcheck de l'image. Sortant : seulement les logs
sur la sortie standard ; aucune base ni aucun appel tant que le vrai code n'est pas écrit.

## 3. Structure détaillée

```
(modèle scripts/templates/php, ou services/__DIR__ une fois généré)
├── README.md          ce fichier
├── Dockerfile         image FrankenPHP (même recette que services/catalog-service)
└── public/
    ├── README.md
    └── index.php      point d'entrée provisoire
```

Fichiers ajoutés par le script dans le service généré (absents du modèle) : `compose.yaml` (depuis
`scripts/templates/compose.template.yaml`) et un dossier `tests/` vide.

| Fichier / dossier | Rôle |
|---|---|
| `README.md` | Documentation du modèle et README initial du service (nom et route substitués). |
| `Dockerfile` | Image du service : FrankenPHP, extensions, Composer, `libs/php`, `contracts/` ; `composer install` seulement si `composer.json` existe. |
| `public/index.php` | **Point d'entrée** provisoire, servi par FrankenPHP : `/healthz`, `/metrics`, 404 sinon. [public/README.md](public/README.md) |

## 4. Fonctionnement technique et fonctionnel

- `scripts/new-service.sh <nom> php <route> [db|nodb]` valide le nom (`^[a-z][a-z0-9-]{1,30}$`) et la route
  (`^/v[0-9]+/[a-z0-9/-]+$`), copie le modèle **sans écraser** les fichiers existants (`cp -Rn`), écrit le
  `compose.yaml` (labels Traefik et Prometheus, pilote de logs, clé publique JWT montée, `DATABASE_URL`
  si `db`), ajoute l'inclusion dans `docker-compose.yml` et, avec `db`, déclare le schéma dans
  `PG_SERVICE_SCHEMAS` et le mot de passe dans `.env.example` / `.env`.
- Le `Dockerfile` copié (même recette que `services/catalog-service/Dockerfile`) copie le dossier du service dans `/app` ; s'il existe un `composer.json`,
  elle lance `composer install` (avec la bibliothèque `libs/php/watchstore-common` copiée sous `/libs/php`).
- `public/index.php` journalise chaque requête (`category=access`) puis répond selon le chemin.

## 5. Flux de données et interactions

1. Le navigateur appelle `http://localhost:8080__ROUTE__…` ; Traefik applique la limite de débit et fait
   vérifier le jeton par Auth (ForwardAuth), puis transmet au conteneur sur le port 8000.
2. FrankenPHP exécute `public/index.php`, qui écrit une ligne JSON sur stdout et renvoie 404 (route non
   implémentée).
3. Docker envoie la ligne de log à Fluent Bit, puis Loki ; Prometheus lit `/metrics` toutes les 2 s.

## 6. Démarrage et exécution

```bash
make new-service NAME=notifs LANG=php ROUTE=/v1/notifs DB=nodb   # sans base
make new-service NAME=search LANG=php ROUTE=/v1/search           # avec schéma PostgreSQL
make config                                                       # valide la configuration
docker compose up -d --build <nom>                                # construit et démarre le service
make db-add-schema NAME=<nom>                                     # si PostgreSQL était déjà initialisé
```

Variables posées par le `compose.yaml` généré :

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | nom du service dans les logs et `/healthz` | le nom donné (code : `__NAME__` si absente) |
| `LOG_LEVEL`, `TZ` | niveau de log, fuseau | `INFO`, `Europe/Paris` (`.env.example`) |
| `JWT_PUBLIC_KEY_PATH` | clé publique pour revérifier les JWT | `/run/secrets/jwt_public.pem` |
| `OTLP_ENDPOINT` | collecteur de traces | `otel-collector:4317` |
| `AUTH_URL` | service Auth | `http://auth:8000` |
| `DATABASE_URL` | PostgreSQL (option `db` seulement) | `postgresql://svc_<schéma>:<mot de passe>@postgres:5432/${POSTGRES_DB}` |

## 7. Exemples pratiques

```bash
make new-service NAME=notifs LANG=php ROUTE=/v1/notifs DB=nodb
docker compose up -d --build notifs
docker compose exec notifs php -r 'echo file_get_contents("http://localhost:8000/healthz");'
# {"status":"ok","service":"notifs"}
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8080/v1/notifs/ping
# {"code":"NOT_FOUND","message":"Route non implémentée","trace_id":null}
docker compose logs notifs | tail -1
# {"ts":"…","level":"info","service":"notifs","language":"php","category":"access","msg":"request","method":"GET","path":"/v1/notifs/ping"}
```

Étapes suivantes affichées par le script : contrat `contracts/openapi/<nom>.v1.yaml` (Swagger UI l'affiche
seul), `.github/CODEOWNERS`, matrice des droits (`docs/security/rbac_matrix.md`).

## 8. Guide de navigation et de maintenance

- **Passer au vrai code** : ajouter un `composer.json` et un projet Symfony en s'inspirant de
  `services/catalog-service` (Kernel, `config/`, `OpsController` pour `/healthz` et `/metrics`, `JsonLogFormatter`
  et `JwtVerifier` de `libs/php/watchstore-common`) ; `public/index.php` devient alors le contrôleur frontal.
- **Modifier le modèle** (`scripts/templates/php`) n'affecte que les services créés ensuite ; les services
  existants ne sont jamais réécrits (`cp -Rn`).
- Garder les marqueurs de nom et de route dans les fichiers `.php` et `.md` du modèle : ce sont les seuls
  fichiers où le script les remplace.
- Logs : `make logs s=<nom>` ; Grafana → Loki `{service="<nom>"}` (profil `obs`).
- La jauge provisoire `watchstore_up` n'a pas de label : Prometheus ajoute `service` à la collecte
  (même règle que `services/catalog-service/src/Infra/HttpMetrics.php` ; un label `service` écrit par le service
  serait renommé `exported_service`).
- Piège : `public/` est servi en statique par FrankenPHP : ne pas y déposer de fichier sensible.

Liens : [README parent](../README.md) · [public](public/README.md)
