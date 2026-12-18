# gateway/ : point d'entrée unique et documentation des contrats

## 1. Présentation et rôle

Tout le trafic du navigateur passe par une seule porte : **Traefik**, sur `GATEWAY_PORT` (8080). Traefik route chaque
préfixe `/v1/...` vers son service, limite le débit et fait vérifier le jeton par le service Auth (ForwardAuth). La
console (`ui/console`) est servie par la même adresse. **Swagger UI** affiche les contrats OpenAPI de `contracts/`.

Ce dossier est toujours démarré (socle, aucun profil). La boutique en ligne (`ui/storefront`) est à part : son propre
Nginx sur `STOREFRONT_PORT` relaie `/api` vers le service `shop`, sans Traefik.

| Sous-dossier | Rôle | README |
|---|---|---|
| `traefik/` | `traefik.yml` (statique), `dynamic.yml` (middlewares `rate-limit`, `jwt-auth`, `api-chain`) | [traefik/README.md](traefik/README.md) |
| `swagger/` | `Dockerfile`, `merge_contracts.py` (fusion « Toutes les API »), `contracts-entrypoint.sh` | [swagger/README.md](swagger/README.md) |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  NAV["Navigateur"] -->|"HTTP :8080"| TR["traefik"]
  GEN["générateur de trafic, tests e2e"] --> TR
  TR -.->|"ForwardAuth /v1/auth/verify"| AUTH["auth"]
  TR -->|"/v1/orders, /v1/customers..."| ORD["orders"]
  TR -->|"/v1/inventory, /v1/reservations..."| INV["inventory"]
  TR -->|"/v1/payments"| PAY["payments"]
  TR -->|"/v1/catalog"| CAT["catalog"]
  TR -->|"/v1/dashboard, /v1/platform..."| DASH["dashboard"]
  TR -->|"/v1/logs, /v1/audit"| LOGS["logs"]
  TR -->|"/ (priorité 1)"| FE["frontend (console)"]
  NAV -->|":8083"| SW["swagger-ui"]
  CON["contracts/openapi"] -.->|"monté :ro"| SW
```

Traefik découvre les services par leurs labels (`traefik.enable=true` dans chaque `compose.yaml`) grâce au socket
Docker monté en lecture seule. Aucune route n'est écrite à la main dans `gateway/`.

## 3. Structure détaillée

```
gateway/
├── README.md
├── compose.yaml        traefik, swagger-ui (socle)
├── traefik/            traefik.yml, dynamic.yml
└── swagger/            Dockerfile, merge_contracts.py, contracts-entrypoint.sh
```

| Conteneur | Image | Port hôte | Montage |
|---|---|---|---|
| `traefik` | `traefik:${TRAEFIK_VERSION}` | 8080 (`GATEWAY_PORT`), 8085 tableau de bord (`TRAEFIK_DASHBOARD_PORT`) | `gateway/traefik` vers `/etc/traefik:ro`, socket Docker `:ro` |
| `swagger-ui` | `watchstore/swagger-ui:dev` (construite, `gateway/swagger/Dockerfile`) | 8083 (`SWAGGER_PORT`) | `contracts/openapi` `:ro`, `contracts-entrypoint.sh` |

## 4. Fonctionnement technique et fonctionnel

- **Chaîne `api-chain`** (`traefik/dynamic.yml`) : `rate-limit` puis `jwt-auth` (ForwardAuth vers Auth). Toutes les
  routes l'utilisent sauf `/v1/auth`, qui n'a que `rate-limit` (on s'y connecte sans jeton).
- Le service revérifie ensuite le JWT RS256 avec la clé publique et contrôle le rôle (401, 403).
- Les appels entre services ne passent pas par Traefik : ils vont directement à `http://<service>:8000`.
- Métriques Traefik sur le port interne 8082, collectées par Prometheus (profil `obs`).
- Swagger UI : la fusion « Toutes les API » est faite au build ; les contrats individuels sont lus au démarrage.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant N as Navigateur
  participant T as Traefik
  participant A as Auth
  participant S as Service
  N->>T: GET /v1/orders (Authorization: Bearer)
  T->>T: rate-limit
  T->>A: GET /v1/auth/verify (ForwardAuth)
  A-->>T: 200 (ou 401)
  T->>S: requête transmise
  S-->>N: réponse (401 / 403 si rôle insuffisant)
```

## 6. Démarrage et exécution

```bash
make up                                  # traefik et swagger-ui démarrent avec le socle
docker compose restart traefik           # après une modification de traefik.yml
docker compose up -d --build swagger-ui  # après une modification d'un contrat
```

| Variable | Rôle | Défaut |
|---|---|---|
| `TRAEFIK_VERSION` | image Traefik | `.env.example` |
| `GATEWAY_PORT` | console et API `/v1` | `8080` |
| `TRAEFIK_DASHBOARD_PORT` | tableau de bord Traefik | `8085` |
| `SWAGGER_PORT`, `SWAGGER_UI_VERSION` | Swagger UI | `8083`, `v5.17.14` |

## 7. Exemples pratiques

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/v1/orders     # 401 : jeton absent
curl -s http://localhost:8083/all/watchstore.v1.json | head -c 200
```

| Besoin | Fichier |
|---|---|
| Changer le débit autorisé | `traefik/dynamic.yml` |
| Changer la route d'un service | labels du `compose.yaml` du service |
| Documenter un nouveau service | `contracts/openapi/<nom>.v1.yaml` |

## 8. Guide de navigation et de maintenance

- Traefik relit `dynamic.yml` seul ; `traefik.yml` demande un redémarrage.
- Logs : `make logs s=traefik`, `make logs s=swagger-ui`.
- Décision : ADR-011 (Traefik comme API gateway).

---
Liens : [README racine](../README.md) · [traefik](traefik/README.md) · [swagger](swagger/README.md) · [contracts](../contracts/README.md)
