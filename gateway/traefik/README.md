# gateway/traefik

## 1. Présentation et rôle

Gateway : configuration statique et middlewares (ForwardAuth, rate limit). Traefik (image
`traefik:${TRAEFIK_VERSION}` = v3.6, socle, `gateway/compose.yaml`) est la porte d'entrée unique : le front
et toutes les API `/v1/...` sont servis sur http://localhost:8080. Les **routes** ne sont pas ici : chaque service
les déclare par des labels dans son `compose.yaml`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  B["Navigateur"] -->|":8080 (entryPoint web)"| T["traefik"]
  T -->|"api-chain = rate-limit + jwt-auth"| S["orders, inventory, payments,<br/>catalog, dashboard, logs, auth /v1/admin"]
  T -->|"rate-limit seul"| AP["auth /v1/auth"]
  T -->|"PathPrefix(/), priorité 1"| F["frontend"]
  T -. "ForwardAuth http://auth:8000/v1/auth/verify" .-> AU["auth"]
  PR["Prometheus"] -->|":8082 metrics"| T
  T -->|"OTLP gRPC"| OC["otel-collector"]
  DS["socket Docker"] -->|labels traefik.*| T
```

Montages : `./gateway/traefik` → `/etc/traefik:ro`, socket Docker en lecture seule. Commande
`--configFile=/etc/traefik/traefik.yml`. Ports hôte : `GATEWAY_PORT` (8080) → 8080, `TRAEFIK_DASHBOARD_PORT`
(8085) → 8081. Labels `prometheus.scrape=true`, `prometheus.port=8082`.

## 3. Structure détaillée

```
gateway/traefik/
├── dynamic.yml
└── traefik.yml
```

| Fichier | Rôle |
|---|---|
| `traefik.yml` | configuration **statique** : entryPoints `web` (:8080), `traefik` (:8081, tableau de bord), `metrics` (:8082) ; fournisseurs `docker` (`exposedByDefault: false`) et `file` ; API et tableau de bord ; métriques Prometheus ; traces OTLP ; logs et journaux d'accès en JSON |
| `dynamic.yml` | configuration **dynamique** (fournisseur `file`) : middlewares `jwt-auth`, `rate-limit`, `api-chain` |

## 4. Fonctionnement technique et fonctionnel

| Middleware | Définition | Effet |
|---|---|---|
| `jwt-auth` | `forwardAuth` vers `http://auth:8000/v1/auth/verify`, `authResponseHeaders: [X-User-Sub, X-User-Roles]` | chaque requête est d'abord soumise à Auth : 2xx = transmise avec les en-têtes d'identité, sinon la réponse d'Auth (401) est renvoyée |
| `rate-limit` | `rateLimit: { average: 50, burst: 100 }` | 50 requêtes/s en moyenne, rafale de 100 (valeurs de départ) |
| `api-chain` | `chain: [rate-limit, jwt-auth]` | protection standard d'une API métier |

Défense en profondeur : derrière la gateway, chaque service revérifie le JWT RS256 avec la clé publique et contrôle
le rôle (401, 403) ; la gateway ne fait que filtrer en amont. Seuls les conteneurs avec `traefik.enable=true` sont
exposés.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant B as Navigateur
  participant T as Traefik
  participant A as Auth
  participant O as Orders
  B->>T: POST /v1/orders (Authorization: Bearer ...)
  T->>T: rate-limit
  T->>A: /v1/auth/verify (en-têtes d'origine)
  A-->>T: 200 + X-User-Sub, X-User-Roles
  T->>O: POST /v1/orders + en-têtes
  O-->>B: 201 (ou 401 / 403 après sa propre vérification)
```

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `TRAEFIK_VERSION` | version | `v3.6` |
| `GATEWAY_PORT` | application et API | `8080` |
| `TRAEFIK_DASHBOARD_PORT` | tableau de bord Traefik | `8085` |

```bash
make up                         # socle ; tableau de bord : http://localhost:8085
docker compose restart traefik  # après modification de traefik.yml (dynamic.yml est surveillé par le fournisseur file)
```

## 7. Exemples pratiques

```bash
curl -i http://localhost:8080/v1/orders                 # sans jeton : 401 (jwt-auth)
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"analyst@watchstore.local","password":"<DEMO_PASSWORD>"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/v1/orders -H "Authorization: Bearer $TOKEN"
curl -s http://localhost:8085/api/http/routers | python3 -m json.tool | grep '"rule"'   # routes connues
```

## 8. Guide de navigation et de maintenance

- Exposer un service : labels `traefik.enable`, `traefik.http.routers.<nom>.rule`,
  `traefik.http.routers.<nom>.middlewares: api-chain@file`, `traefik.http.services.<nom>.loadbalancer.server.port`
  dans son `compose.yaml` (voir `services/orders-service/compose.yaml`) ; rien à changer ici.
- Ajuster le débit : `rate-limit` dans `dynamic.yml` (après test de charge).
- Pièges : `api.insecure: true` expose le tableau de bord sans authentification (port lié à `127.0.0.1` seulement) ;
  une route sans middleware n'a aucune vérification de jeton à la gateway.
- Logs : `docker compose logs traefik` (journaux d'accès JSON), Loki `{service="traefik"}` ; traces dans Jaeger.

**Responsable** : P1 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
