# Service auth (Python / FastAPI)

Connexion par email et mot de passe (bcrypt), JWT RS256 de 15 minutes, refresh token à usage unique,
jetons courts des comptes techniques (`service_account` + scopes), administration des comptes et des rôles (ADR-013).
Seul ce service possède la clé privée ; les autres services (Python et PHP) vérifient avec la clé publique.

## 1. Présentation et rôle

Auth est la **source d'identité** de WatchStore. Il :

- authentifie les **comptes humains** (`POST /v1/auth/login`) et leur remet un JWT d'accès + un refresh token ;
- délivre les jetons des **comptes techniques** (`POST /v1/auth/token`) utilisés pour les appels de service à service
  (`svc-orders`, `svc-catalog`, `svc-web`) ;
- sert de **ForwardAuth** à Traefik (`GET /v1/auth/verify`) : chaque requête vers une route protégée passe d'abord par lui ;
- expose l'**administration** des comptes, des rôles, des comptes techniques et des refus d'accès (écran « Comptes & accès »
  du front, rôle `admin`).

Il ne contient aucune donnée client du site marchand : ses utilisateurs sont les employés WatchStore (schéma `auth`).
Chaque connexion, échec, refus et action d'administration est journalisé avec `category="audit"` :
il arrive automatiquement dans le journal d'audit chaîné du service Logs.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  FE["Front SolidJS"] -->|"HTTP /v1/auth/login, /refresh, /me"| T["Traefik :8080"]
  GEN["Générateur de trafic"] -->|"HTTP /v1/auth/token (svc-web)"| T
  SHOP["Boutique services/shop-service"] -->|"POST /v1/auth/token direct (svc-web)"| A
  T -->|"ForwardAuth GET /v1/auth/verify"| A["auth :8000"]
  T -->|"/v1/auth (rate-limit)<br/>/v1/admin (api-chain)"| A
  ORD["orders"] -->|"POST /v1/auth/token direct<br/>http://auth:8000"| A
  CAT["catalog (PHP)"] -->|"POST /v1/auth/token direct"| A
  A -->|"SQL (svc_auth)"| PG[("PostgreSQL<br/>schéma auth")]
  A -->|"INCR / EXPIRE"| R[("Redis")]
  A -->|"stdout JSON<br/>category=audit"| FB["Fluent Bit"]
  FB --> LOKI[("Loki")]
  FB -->|"watchstore.audit.v1"| K[["Kafka"]] --> LOGS["service logs"]
  SEED["seed-auth"] -->|"SQL"| PG
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Traefik (routes `/v1/auth`, `/v1/admin`, ForwardAuth de toutes les routes `api-chain`) | HTTP |
| Entrant | `orders`, `catalog`, `shop` (compte `svc-web`) : jeton de compte technique, appel direct sur le réseau Docker | HTTP |
| Entrant | Front (connexion, refresh, profil, écran admin), générateur de trafic (compte `svc-web`) | HTTP via Traefik |
| Sortant | PostgreSQL, schéma `auth` (rôle `svc_auth`, `search_path = auth`) | SQL (asyncpg) |
| Sortant | Redis `redis://redis:6379/0` : compteur de tentatives | protocole Redis |
| Sortant | Fluent Bit (pilote Docker `fluentd`) > Loki, et Kafka `watchstore.audit.v1` pour l'audit | logs JSON |
| Sortant | otel-collector:4317 (traces) ; Prometheus collecte `/metrics` | OTLP gRPC, HTTP |
| Fichiers montés | `secrets/jwt_private.pem` (seul service à la monter), `secrets/jwt_public.pem` | lecture seule |

Aucun topic Kafka n'est produit directement par le code : Auth n'a pas de table outbox.

## 3. Structure détaillée

```
services/auth-service/
├── README.md
├── compose.yaml            conteneur auth (inclus par docker-compose.yml à la racine)
├── pyproject.toml          métadonnées et configuration pytest (développement local)
├── requirements.txt        dépendances installées dans l'image
├── app/                    code du service (voir app/README.md)
│   ├── __init__.py
│   ├── main.py             point d'entrée : application FastAPI, lifespan, inclusion des routers
│   ├── seed.py             données de démonstration (conteneur seed-auth, python -m app.seed)
│   ├── routers/            routes /v1/auth/* (auth.py) et /v1/admin/* (admin.py)
│   ├── services/           règles métier : connexion et jetons, administration des comptes
│   ├── repositories/       user_repository.py : accès SQL au schéma auth
│   ├── security/           tokens.py (JWT RS256), passwords.py (bcrypt, SHA-256), ratelimit.py (Redis)
│   ├── core/               config.py : variables d'environnement
│   └── schemas/            contract_models.py GÉNÉRÉ depuis contracts/openapi/auth.v1.yaml
└── tests/
    └── test_auth_unit.py   tests unitaires (voir tests/README.md)
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | Fichier de **démarrage** : image `services/auth-service/Dockerfile`, variables, montage des clés, labels Traefik (`auth-public` sur `/v1/auth` avec `rate-limit@file`, `auth-admin` sur `/v1/admin` avec `api-chain@file`) et Prometheus. `user: ${HOST_UID:-1000}` pour lire la clé privée en `chmod 600`. |
| `pyproject.toml` | **Config** de développement : dépendances, `watchstore-common` en éditable, pytest `asyncio_mode = "auto"`. Non utilisé par l'image. |
| `requirements.txt` | Dépendances propres (uvicorn, bcrypt, redis), installées par l'image après `libs/python`. |
| `app/` | Code applicatif ; **point d'entrée** `app/main.py` (`uvicorn app.main:app`). |
| `app/schemas/contract_models.py` | **Généré** par datamodel-codegen depuis le contrat ; comparé octet par octet en CI. Ne pas modifier. |
| `tests/` | Tests unitaires sans base ni Redis. |

Dossiers non créés : `clients/` (Auth n'appelle aucun autre service ; Redis ne sert qu'à la limite de tentatives, dans `security/ratelimit.py`), `models/` (tables décrites en SQL dans `data/databases/postgres/sql/04_auth.sql`, lignes asyncpg converties en dictionnaires), `exceptions/` (seul le format commun `ApiError` de `watchstore_common.errors` est utilisé).

## 4. Fonctionnement technique et fonctionnel

| Route | Accès | Effet |
|---|---|---|
| `POST /v1/auth/login` `{email, password}` | publique (rate-limit Traefik) | Limitation Redis : 5 tentatives par minute et par couple email + IP du client (`X-Forwarded-For` de Traefik), puis **429** `TOO_MANY_ATTEMPTS`. Vérifie bcrypt ; **401** `UNAUTHENTICATED` « Identifiants invalides » que le compte existe ou non. Renvoie `access_token`, `token_type`, `expires_in`, `refresh_token`. |
| `POST /v1/auth/token` `{client_id, api_key}` | publique | Jeton d'un compte technique : `sub = svc:<client_id>`, rôle `service_account`, scopes de `service_clients.allowed_scopes`. Pas de refresh token. |
| `POST /v1/auth/refresh` `{refresh_token}` | publique | Usage unique : l'ancien est révoqué en étant consommé, un nouveau est émis (valable 24 h). |
| `GET /v1/auth/verify` | ForwardAuth | 200 + `X-User-Sub`, `X-User-Roles` ; 401 sinon (journalisé `access_denied`). |
| `GET /v1/auth/me` | jeton | `sub`, `roles` ; pour un compte humain (sub = uuid de 36 caractères) aussi `email`, `display_name`, `created_at`, `last_login_at`. |
| `GET /v1/admin/users` | admin | Comptes, rôles, actif, dates. |
| `POST /v1/admin/users` `{email, display_name, password, roles}` | admin | 201 `{user_id}` ; mot de passe ≥ 12 caractères, rôles connus, sinon 422 `VALIDATION_FAILED`. |
| `PATCH /v1/admin/users/{id}` `{is_active?, display_name?}` | admin | Désactiver révoque les refresh tokens ; 404 si inconnu. |
| `DELETE /v1/admin/users/{id}` | admin | 204 ; rôles et sessions en cascade, `granted_by` remis à NULL chez les autres. |
| `POST /v1/admin/users/{id}/password` `{password}` | admin | 204 ; sessions révoquées. |
| `GET /v1/admin/roles` / `POST /v1/admin/roles` `{user_id, role, action: grant\|revoke}` | admin | Liste avec nombre de comptes actifs / attribution ou retrait. |
| `GET /v1/admin/clients` | admin | Comptes techniques et scopes (jamais la clé). |
| `GET /v1/admin/denials?limit=50` | admin | Derniers échecs de connexion, lus dans `auth.access_denials` (200 au plus) ; les refus de jeton sont dans `/v1/audit` (service Logs). |

Mécanismes :

- **JWT RS256** (`security/tokens.py`) : claims `iss=watchstore-auth`, `aud=["watchstore"]`, `sub`, `roles`, `scopes`, `iat`, `exp`, `jti`,
  en-tête `kid=watchstore-key-1`, durée `JWT_ACCESS_TTL_SECONDS` (900 s). Aucune donnée personnelle dans le jeton.
- **Vérification** : la bibliothèque commune (`watchstore_common.security`) sert à la fois au ForwardAuth (`/verify`) et aux
  routes d'administration (`require_role("admin")`).
- **Secrets hachés** (`security/passwords.py`) : bcrypt coût 12 pour les mots de passe et les clés d'API ; `$2y$` (PHP) accepté.
  Les refresh tokens ne sont stockés que sous forme d'empreinte SHA-256.
- **Garde-fou `SELF_LOCKOUT`** (409) : un admin ne peut ni retirer son propre rôle admin, ni désactiver ni supprimer son compte.
- **Événements d'audit** émis (`log(..., category="audit")`) : `login_succeeded`, `login_failed`, `login_rate_limited`,
  `service_token_refused`, `admin_user_created`, `admin_role_changed`, `admin_user_updated`, `admin_user_deleted`,
  `admin_password_reset`, plus `access_denied` émis par la bibliothèque commune.
- **Comptes techniques** (`seed.py`) : `svc-orders` {`catalog:read`, `inventory:reserve`, `payments:charge`},
  `svc-catalog` {`inventory:init`, `orders:exists`}, `svc-web` {`orders:create`, `fraud:read`} (boutique et générateur
  de trafic ; `fraud:read` ouvre `GET /v1/fraud/customers/{id}` du Dashboard). Les scopes sont réécrits à chaque
  `make seed` : une base existante doit être re-seedée pour que `svc-web` obtienne `fraud:read`.

Tables du schéma `auth` (`data/databases/postgres/sql/04_auth.sql`) : `users`, `roles` (5 lignes fixes), `user_roles`,
`service_clients`, `refresh_tokens`, `access_denials`.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant B as Navigateur
  participant T as Traefik
  participant A as Auth
  participant R as Redis
  participant DB as PostgreSQL auth
  participant S as Service métier
  B->>T: POST /v1/auth/login {email, password}
  T->>A: (rate-limit uniquement)
  A->>R: INCR login-attempts:email|ip
  A->>DB: SELECT users + roles
  A->>DB: UPDATE last_login_at, INSERT refresh_tokens (empreinte)
  A-->>B: access_token (15 min) + refresh_token
  B->>T: GET /v1/orders + Bearer
  T->>A: GET /v1/auth/verify (ForwardAuth)
  A-->>T: 200 X-User-Sub, X-User-Roles
  T->>S: requête + en-têtes
  S->>S: revérifie le JWT (clé publique) puis le rôle
```

Les journaux d'audit suivent : `stdout` > Fluent Bit > Loki, et pour `category=audit` > Kafka `watchstore.audit.v1` >
service Logs > `audit.events`.

## 6. Démarrage et exécution

Prérequis : `make init` (crée `.env` et les clés `secrets/jwt_*.pem`), PostgreSQL et Redis (socle).

```bash
make up                                   # socle, dont auth et seed-auth
docker compose up -d --build auth         # reconstruire après modification (ou make restart s=auth)
make seed                                 # rejoue seed-auth (idempotent)

# Tests unitaires (depuis services/auth-service)
pip install -e ../../libs/python/watchstore_common bcrypt redis pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
```

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | Nom dans les logs et traces | `auth` |
| `DATABASE_URL` | `postgresql://svc_auth:${AUTH_DB_PWD}@postgres:5432/${POSTGRES_DB}` | (compose) |
| `AUTH_DB_PWD` | Mot de passe du rôle `svc_auth` | `CHANGE_ME` dans `.env.example`, aléatoire après `make init` |
| `REDIS_URL` | Compteur de tentatives | `redis://redis:6379/0` |
| `JWT_PRIVATE_KEY_PATH` | Clé de signature | `/run/secrets/jwt_private.pem` |
| `JWT_PUBLIC_KEY_PATH` | Clé de vérification | `/run/secrets/jwt_public.pem` |
| `JWT_ACCESS_TTL_SECONDS` | Durée du jeton d'accès | `900` |
| `JWT_KEY_ID`, `REFRESH_TTL_SECONDS`, `LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS` | Réglages (code, `core/config.py`) | `watchstore-key-1`, `86400`, `5`, `60` |
| `DEMO_PASSWORD` | Mot de passe des comptes de démonstration (seed) | `CHANGE_ME` |
| `SVC_ORDERS_API_KEY`, `SVC_CATALOG_API_KEY`, `SVC_WEB_API_KEY` | Clés des comptes techniques (seed) | `CHANGE_ME` |
| `HOST_UID` | uid du processus (lecture de la clé privée) | `1000` |
| `FORWARDED_ALLOW_IPS` | Lu par uvicorn : émetteurs autorisés pour `X-Forwarded-For` (IP réelle du client pour la limite de connexion) | `"*"` (compose) ; `127.0.0.1` sans lui |
| `LOG_LEVEL`, `TZ`, `OTLP_ENDPOINT` | Logs, fuseau, traces | `INFO`, `Europe/Paris`, `otel-collector:4317` |

## 7. Exemples pratiques

```bash
# Connexion (mot de passe = DEMO_PASSWORD du .env)
curl -s -X POST localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@watchstore.local","password":"'"$DEMO_PASSWORD"'"}'
# {"access_token":"eyJ...","token_type":"Bearer","expires_in":900,"refresh_token":"9f1c..."}

TOKEN=...   # access_token ci-dessus
curl -s localhost:8080/v1/auth/me -H "Authorization: Bearer $TOKEN"
# {"sub":"<uuid>","roles":["admin"],"email":"admin@watchstore.local","display_name":"Admin",...}

# Jeton d'un compte technique
curl -s -X POST localhost:8080/v1/auth/token -H 'Content-Type: application/json' \
  -d '{"client_id":"svc-web","api_key":"'"$SVC_WEB_API_KEY"'"}'

# Donner le rôle analyst à un compte
curl -s -X POST localhost:8080/v1/admin/roles -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"user_id":"<uuid>","role":"analyst","action":"grant"}'
# 6e tentative de connexion ratée en moins d'une minute : 429 {"code":"TOO_MANY_ATTEMPTS",...}
```

```sql
-- Dans pgAdmin (base watchstore) : comptes et rôles
SELECT u.email, array_agg(r.name) FROM auth.users u JOIN auth.user_roles ur USING (user_id)
JOIN auth.roles r USING (role_id) GROUP BY u.email;
```

| Pour… | Ouvrir |
|---|---|
| Changer une règle de connexion | `app/services/auth_service.py` (administration : `app/services/admin_service.py`) |
| Ajouter ou modifier une route | `app/routers/auth.py` ou `app/routers/admin.py` |
| Changer le contenu du jeton | `app/security/tokens.py` (et `libs/python/.../security.py`, `libs/php/.../JwtVerifier.php` si un claim devient obligatoire) |
| Changer une requête SQL | `app/repositories/user_repository.py` (tables dans `data/databases/postgres/sql/04_auth.sql`) |
| Ajouter un compte technique ou un scope | `app/seed.py` + variable dans `.env.example` + `compose.yaml` et `tools/compose.yaml` |

## 8. Guide de navigation et de maintenance

- **Nouvelle route** : la décrire d'abord dans `contracts/openapi/auth.v1.yaml`, régénérer `app/schemas/contract_models.py`
  (commande datamodel-codegen de `.github/workflows/ci.yml`), puis coder la route dans `app/routers/` et la règle dans `app/services/`. Sous `/v1/admin`, Traefik
  applique déjà `api-chain` ; sous `/v1/auth`, seule la limitation de débit s'applique : protéger la route avec
  `current_principal` ou `require_role`.
- **Nouveau rôle** : contrainte `CHECK` de `auth.roles` (SQL), ensemble `ROLES` de `services/admin_service.py`, matrice
  `docs/security/rbac_matrix.md`, et les `require_role` des services concernés.
- **Logs** : `make logs s=auth` ou `docker compose logs -f auth` ; dans Grafana/Loki `{service="auth"}` ; journal d'audit
  via `GET /v1/audit` (service Logs).
- **Erreurs fréquentes** :
  - `PermissionError` sur `/run/secrets/jwt_private.pem` au démarrage : uid différent de 1000, définir `HOST_UID=$(id -u)`.
  - 401 partout après `make reset` + `make init` : les clés ont changé, se reconnecter.
  - Comptes absents : `seed-auth` attend qu'auth soit sain ; relancer `make seed`.
  - Limite de connexion qui bloque tous les utilisateurs d'un même e-mail quelle que soit leur IP : vérifier que
    `FORWARDED_ALLOW_IPS` est bien posée (`docker compose exec auth env | grep FORWARDED`). uvicorn tourne avec
    `--proxy-headers` (image `services/auth-service/Dockerfile`) et ne lit `X-Forwarded-For` que si l'émetteur est autorisé ;
    `"*"` est sûr ici car auth n'a aucun port publié et Traefik (sans `forwardedHeaders.trustedIPs`) remplace l'en-tête
    envoyé par le client. `request.client.host` est alors l'IP réelle du client.
- `GET /v1/admin/denials` ne liste que les **échecs de connexion** (401 `bad_credentials` de `/v1/auth/login`), seuls
  écrits dans `access_denials` ; les refus 401/403 de la vérification des jetons (tous services) sont dans le journal
  d'audit du service Logs (`GET /v1/audit?action=access_denied`).

---
Liens : [README parent (services)](../README.md) · [app/](app/README.md) · [tests/](tests/README.md)
