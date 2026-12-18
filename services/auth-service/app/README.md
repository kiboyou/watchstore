# services/auth-service/app : code du service Auth

## 1. Présentation et rôle

Paquet Python `app`, chargé par uvicorn (`app.main:app`, port 8000) dans l'image construite par `../Dockerfile`.
Il contient toute la logique d'Auth : routes HTTP, émission des JWT RS256, hachage des secrets, limitation des
tentatives de connexion, accès au schéma PostgreSQL `auth` et script de données de démonstration.
Le code suit le découpage imposé par le cours : un dossier par responsabilité, comme les couches d'un projet Spring Boot.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik / services"] -->|"HTTP"| R["routers/<br/>auth.py, admin.py"]
  MAIN["main.py<br/>create_app, lifespan"] --> R
  R --> S["services/<br/>auth_service, admin_service"]
  S --> SEC["security/<br/>tokens, passwords, ratelimit"]
  SEC -->|"Redis"| RD[("Redis")]
  S --> REPO["repositories/<br/>user_repository.py"] -->|"SQL"| PG[("PostgreSQL auth")]
  MAIN --> CORE["core/config.py"]
  SEED["seed.py"] --> SEC
  SEED -->|"SQL"| PG
  MAIN --> LIB["watchstore_common<br/>app_factory, security, errors, logs"]
```

Entrant : requêtes HTTP (Traefik, ForwardAuth, appels directs d'orders et de catalog). Sortant : PostgreSQL (asyncpg),
Redis, logs JSON sur stdout, clé privée lue sur disque.

## 3. Structure détaillée

```
app/
├── __init__.py
├── main.py                  point d'entrée : application, lifespan, inclusion des routers
├── seed.py                  python -m app.seed (conteneur seed-auth)
├── routers/
│   ├── auth.py              /v1/auth/login, token, refresh, verify, me
│   └── admin.py             /v1/admin/users, roles, clients, denials
├── services/
│   ├── auth_service.py      connexion, jetons, refresh, profil
│   └── admin_service.py     comptes et rôles, garde-fou SELF_LOCKOUT
├── repositories/
│   └── user_repository.py   UserStore : tout le SQL du schéma auth
├── security/
│   ├── tokens.py            TokenIssuer (JWT RS256), new_refresh_token
│   ├── passwords.py         bcrypt coût 12, empreinte SHA-256
│   └── ratelimit.py         LoginRateLimiter (Redis, fenêtre fixe)
├── core/
│   └── config.py            Settings et instance settings
└── schemas/
    └── contract_models.py   GÉNÉRÉ depuis contracts/openapi/auth.v1.yaml
```

| Dossier | Équivalent Spring Boot | Rôle |
|---|---|---|
| `main.py` | classe `@SpringBootApplication` | `create_app` (logs, `/healthz`, `/metrics`, traces, erreurs), lifespan (pool asyncpg 1 à 10, `TokenIssuer`, `LoginRateLimiter`), `include_router`. Rien d'autre. |
| `routers/` | `controller` | Déclare les routes, lit la requête (corps, IP, principal) et appelle un service. Aucune règle métier. |
| `schemas/` | `dto` | `contract_models.py` **généré**, non importé, comparé octet par octet en CI. Les routes lisent des `dict`, comme avant le découpage. |
| `services/` | `service` | Règles métier : limite de tentatives, message 401 identique, refresh à usage unique, mot de passe ≥ 12, `ROLES`, `SELF_LOCKOUT` (409), événements d'audit. |
| `repositories/` | `repository` | `UserStore` : seul module (avec `seed.py`) qui écrit du SQL, tables sans préfixe (`search_path = auth`). |
| `security/` | configuration Spring Security | Émission des JWT, hachage bcrypt, limite de tentatives. La vérification des jetons et des rôles (401/403) vient de `watchstore_common.security`. |
| `core/` | `application.yml` + `@Configuration` | `Settings` (pydantic-settings) : Redis, clé privée, `kid`, durées, seuils. |
| `seed.py` | `CommandLineRunner` | Comptes de démonstration et comptes techniques ; reste à la racine de `app` pour garder l'entrypoint `python -m app.seed`. |

Dossiers non créés : `clients/` (aucun appel à un autre service ; Redis sert seulement à la limite de tentatives),
`models/` (lignes asyncpg converties en dictionnaires, tables décrites en SQL), `exceptions/` (format commun `ApiError`
de `watchstore_common.errors`).

## 4. Fonctionnement technique et fonctionnel

- Le **lifespan** ouvre le pool PostgreSQL, lit la clé privée et ouvre Redis ; les objets sont posés dans `app.state`
  (`store`, `issuer`, `limiter`). Les routers les lisent par `request.app.state` et les passent aux services.
- `auth_service._with_refresh()` émet le couple jeton d'accès + refresh token (empreinte stockée via `store_refresh`).
- `UserStore.consume_refresh` révoque en un seul `UPDATE ... RETURNING` (usage unique, pas de course) ; désactivation et
  changement de mot de passe révoquent les sessions ; suppression en transaction.
- `seed.py` est idempotent : `ON CONFLICT DO NOTHING` pour les comptes humains, `DO UPDATE` pour les clés et scopes des
  comptes techniques.
- Tous les modules journalisent avec le logger `auth` ; les événements sensibles portent `category="audit"`.

## 5. Flux de données et interactions

1. `POST /v1/auth/login` : `routers/auth.login` > `auth_service.login` > `ratelimit.allow("email|ip")` >
   `UserStore.find_active_by_email` > `passwords.verify_secret` > `touch_login` > `tokens.issue` + `store_refresh` > JSON.
2. `POST /v1/auth/refresh` : `passwords.fingerprint` > `UserStore.consume_refresh` > `UserStore.roles` > nouveau couple.
3. `GET /v1/auth/verify` : `watchstore_common.security.current_principal` > en-têtes `X-User-Sub`, `X-User-Roles`.
4. Routes admin : `require_role("admin")` > `admin_service.*` > `UserStore.*` > `log(..., category="audit")`.

## 6. Démarrage et exécution

Le code n'est jamais lancé seul : `docker compose up -d --build auth` (voir `../compose.yaml` pour les variables).
En local, depuis `services/auth-service` : `uvicorn app.main:app --port 8000` exige `DATABASE_URL`, `REDIS_URL`,
`JWT_PRIVATE_KEY_PATH` et `JWT_PUBLIC_KEY_PATH` valides. Script de seed :
`DATABASE_URL=... DEMO_PASSWORD=... SVC_ORDERS_API_KEY=... SVC_CATALOG_API_KEY=... SVC_WEB_API_KEY=... python -m app.seed`.

| Variable | Rôle | Défaut (`core/config.py`) |
|---|---|---|
| `REDIS_URL` | Compteur de tentatives | `redis://redis:6379/0` |
| `JWT_PRIVATE_KEY_PATH` | Clé privée | `/run/secrets/jwt_private.pem` |
| `JWT_ACCESS_TTL_SECONDS` | Durée du jeton | `900` |
| `REFRESH_TTL_SECONDS` | Durée du refresh token | `86400` |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_WINDOW_SECONDS` | Limitation | `5` / `60` |

## 7. Exemples pratiques

```python
from app.security.tokens import TokenIssuer
t = TokenIssuer(open("secrets/jwt_private.pem").read(), "watchstore-key-1", 900).issue("u-1", ["analyst"])
# {'access_token': 'eyJ...', 'token_type': 'Bearer', 'expires_in': 900}
```

| Pour… | Ouvrir |
|---|---|
| Ajouter une route | `routers/auth.py` ou `routers/admin.py` (après le contrat), règle dans `services/` |
| Modifier une requête SQL | `repositories/user_repository.py` |
| Changer le coût bcrypt | `security/passwords.py` (`COST`) |
| Changer la clé de limitation | `services/auth_service.py` (`login`) et `security/ratelimit.py` |

## 8. Guide de navigation et de maintenance

- Toute nouvelle action sensible doit appeler `log(logger, niveau, "nom_stable", category="audit", user_sub=...)`
  pour entrer au journal d'audit.
- Ne jamais renvoyer `password_hash` ni `api_key_hash` : `user_repository.py` sélectionne explicitement les colonnes.
- Un router n'appelle jamais le SQL directement, sauf les listes en lecture seule de `/v1/admin` qui renvoient le
  résultat du dépôt tel quel.
- Après modification : `make restart s=auth` puis `docker compose logs -f auth`.
- `schemas/contract_models.py` se régénère avec `make gen`, jamais à la main.

---
Liens : [README parent (services/auth-service)](../README.md)
