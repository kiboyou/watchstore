# docs/security/ : droits d'accès (RBAC)

## 1. Présentation et rôle

Ce dossier contient la **matrice des droits** de WatchStore : pour chaque action d'API (REST et GraphQL), ce que peut
faire chacun des cinq rôles (`admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`), ainsi que les
**scopes** des trois comptes techniques. C'est la référence fonctionnelle de la sécurité ; le code l'applique route
par route (ADR-013). Principe : en cas de doute, refus (moindre droit).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  M["docs/security/<br/>rbac_matrix.md"] -->|"spécifie"| PY["libs/python security.py<br/>require_role(...)"]
  M -->|"spécifie"| PHP["libs/php JwtVerifier.php<br/>requireRole(...)"]
  M -->|"spécifie"| GQL["contracts/graphql<br/>directive @auth"]
  M -->|"scopes"| SEED["services/auth-service/app/seed.py<br/>SERVICE_CLIENTS"]
  T["Traefik ForwardAuth<br/>/v1/auth/verify"] -->|"401 si jeton invalide"| PY
```

- **Entrant** : cité par `services/auth-service/app/seed.py` (commentaire des scopes), `docs/FLUX.md` (section 5), les README des
  services.
- **Sortant** : décrit les contrôles réalisés par les bibliothèques communes et le catalogue.

## 3. Structure détaillée

```
docs/security/
├── README.md
└── rbac_matrix.md
```

| Fichier | Rôle | Quand le lire |
|---|---|---|
| `rbac_matrix.md` | Tableau action × rôle (L = lire, E = écrire, non = 403), scopes des comptes techniques (`svc-orders`, `svc-catalog`, `svc-web`), note sur PySpark (aucun appel d'API, rôle PostgreSQL `svc_analytics`), mécanismes d'implémentation | Avant d'ajouter une route, un rôle ou un compte technique ; pour expliquer un 403 |

## 4. Fonctionnement technique et fonctionnel

- **Jeton** : JWT RS256 émis par Auth (15 min), avec `roles` et, pour un compte technique, `scopes`.
- **Double contrôle** : Traefik vérifie le jeton (ForwardAuth) ; le service le revérifie avec la clé publique puis
  contrôle le rôle : 401 si jeton absent ou invalide, 403 si rôle ou scope manquant.
- **Python** : `require_role(*roles, scope=None)` (`libs/python/watchstore_common/src/watchstore_common/security.py`) ;
  le scope n'est exigé que d'un `service_account`.
- **PHP** : `JwtVerifier::requireRole(...)` (`libs/php/watchstore-common/src/JwtVerifier.php`) ; en GraphQL, `@auth`
  appliqué champ par champ par `services/catalog-service/src/GraphQL/SchemaFactory.php` (erreur `FORBIDDEN`).
- **Scopes** (`services/auth-service/app/seed.py`) : `svc-orders` {`catalog:read`, `inventory:reserve`, `payments:charge`},
  `svc-catalog` {`inventory:init`, `orders:exists`}, `svc-web` {`orders:create`}.
- Chaque refus 401/403 est journalisé `category="audit"` et rejoint le journal d'audit chaîné.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant U as Client (rôle analyst)
  participant T as Traefik
  participant A as Auth
  participant O as Orders
  U->>T: POST /v1/orders (Bearer)
  T->>A: GET /v1/auth/verify
  A-->>T: 200 (X-User-Roles: analyst)
  T->>O: POST /v1/orders
  O->>O: require_role("admin", "service_account", scope="orders:create")
  O-->>U: 403 {code, message, trace_id} + log audit access_denied
```

## 6. Démarrage et exécution

Rien à exécuter. Les comptes de démonstration (un par rôle) et les comptes techniques sont créés par `seed-auth` au
démarrage (`make up`, ou `make seed` pour rejouer).

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_ACCESS_TTL_SECONDS` | Durée de vie du jeton d'accès | `900` |
| `DEMO_PASSWORD` | Mot de passe des comptes `<rôle>@watchstore.local` | `CHANGE_ME` (remplacé par `make init`) |
| `SVC_ORDERS_API_KEY`, `SVC_CATALOG_API_KEY`, `SVC_WEB_API_KEY` | Clés des comptes techniques | `CHANGE_ME` |

## 7. Exemples pratiques

```bash
make test-e2e   # vérifie 401 sans jeton, 401 jeton invalide, 403 analyst sur POST /v1/orders, 200 analyst en lecture

TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"analyst@watchstore.local","password":"<DEMO_PASSWORD>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/v1/platform/health -H "Authorization: Bearer $TOKEN"   # 403
```

Derniers refus : `GET /v1/admin/denials` (rôle admin), écran « Comptes & accès ».

## 8. Guide de navigation et de maintenance

- **Nouvelle route** : ajouter la ligne dans `rbac_matrix.md`, puis `require_role(...)` dans le service (ou `@auth` dans
  le GraphQL) et le rôle dans la description du contrat OpenAPI.
- **Nouveau compte technique** : `SERVICE_CLIENTS` de `services/auth-service/app/seed.py`, sa clé dans `.env.example`, la
  ligne des scopes ici.
- **Diagnostic d'un 403** : rôle du jeton (`GET /v1/auth/me`), route dans `rbac_matrix.md`, puis logs
  `docker compose logs <service>` (message `access_denied`) ou `GET /v1/audit`.
- **Piège** : la matrice décrit l'intention ; le tableau « réellement appliqué » de `docs/FLUX.md` (section 5) suit le
  code. En cas d'écart, le code fait foi et la matrice doit être corrigée.

---
Liens : [README parent](../README.md)
