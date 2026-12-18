# services/catalog-service/src/Controller : routes HTTP du catalogue

## 1. Présentation et rôle

Les deux contrôleurs Symfony du service, déclarés par attributs `#[Route]` (importés par `config/routes.yaml`) :

- `GraphQLController` : la route métier unique `POST /v1/catalog/graphql` ;
- `OpsController` : les routes techniques communes à tous les services, `GET /healthz` et `GET /metrics`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik /v1/catalog<br/>(ForwardAuth)"] -->|"POST /v1/catalog/graphql"| GC["GraphQLController"]
  O["orders"] -->|"POST /v1/catalog/graphql<br/>jeton svc-orders"| GC
  GC -->|"verify()"| JWT["JwtVerifier (libs/php)"]
  GC -.->|"get() à la demande<br/>(appel Inventory / Orders)"| ST["Infra/ServiceToken → auth, Redis"]
  GC -->|"build() + executeQuery"| SF["GraphQL/SchemaFactory → Catalog/Resolvers"]
  P["Prometheus"] -->|"GET /metrics"| OC["OpsController"]
  HC["healthcheck Docker"] -->|"GET /healthz"| OC
  OC -->|"lecture"| R[("Redis (promphp)")]
```

## 3. Structure détaillée

```
Controller/
├── GraphQLController.php
└── OpsController.php
```

| Fichier | Rôle |
|---|---|
| `GraphQLController.php` | **Point d'entrée métier.** Vérifie le JWT (401 sinon), lit `{query, variables, operationName}`, pose `graphql.operation.name` sur le span, construit le contexte (`principal`, `service_headers` paresseux, `stock_cache`) et exécute la requête avec graphql-php (`DebugFlag::NONE`). |
| `OpsController.php` | `/healthz` renvoie `{"status":"ok","service":"catalog"}` ; `/metrics` rend le registre Prometheus (Redis) au format texte. Sans authentification. |

## 4. Fonctionnement technique et fonctionnel

- L'authentification est faite **avant** l'exécution GraphQL : jeton absent, expiré ou invalide → HTTP 401,
  corps `{"errors":[{"message":"<motif>","extensions":{"code":"UNAUTHENTICATED"}}]}` (motifs `missing_token`,
  `expired_token`, `invalid_token`, `invalid_claims`).
- Les rôles ne sont pas contrôlés ici mais champ par champ dans `SchemaFactory`.
- Le jeton du compte technique `svc-catalog` n'est **pas** demandé d'office : le contexte contient une
  fonction `service_headers` que les résolveurs appellent seulement avant un appel à Inventory ou Orders
  (une fois au plus par requête, cache Redis puis Auth). Une lecture sans `stock` ni `totalAvailable`
  fonctionne donc même si Auth est arrêté.
- La réponse GraphQL est toujours HTTP 200 (erreurs métier dans `errors[]`).
- `/healthz` et `/metrics` ne sont ni tracés ni comptés (`TelemetrySubscriber::isTracked`).

## 5. Flux de données et interactions

1. Corps JSON décodé (`[]` si invalide, donc requête vide).
2. `JwtVerifier::verify(Authorization, 'POST', '/v1/catalog/graphql')` → `Principal`.
3. Contexte : `principal`, `service_headers` (fonction → `ServiceToken::get()` → en-tête
   `Authorization: Bearer <jeton svc-catalog>`, appelée à la demande) et `stock_cache` (`ArrayObject`).
4. `SchemaFactory::build()` puis `GraphQL::executeQuery(schema, query, null, context, variables)`.
5. `JsonResponse($result->toArray())`.

## 6. Démarrage et exécution

Démarré avec le service (`make up`). Dépendances : clé publique (`JWT_PUBLIC_KEY_PATH`), MongoDB, puis
selon les champs demandés Auth et Redis (jeton de service), Inventory et Orders. Port interne 8000 ; publication
uniquement de `/v1/catalog` par Traefik.

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | clé de vérification du JWT | `/run/secrets/jwt_public.pem` |
| `AUTH_URL`, `SVC_CATALOG_API_KEY` | jeton de service (via `ServiceToken`) | `http://auth:8000`, `.env` |
| `REDIS_HOST` | métriques lues par `/metrics` | `redis` |

## 7. Exemples pratiques

```bash
curl -s -X POST http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"operationName":"Fiche","query":"query Fiche($id: ID!){ product(productId:$id){ name status currentPrice{formatted} } }","variables":{"id":"WS-000001"}}'
# {"data":{"product":{"name":"…","status":"ACTIVE","currentPrice":{"formatted":"… €"}}}}

docker compose exec catalog php -r 'echo file_get_contents("http://localhost:8000/metrics");' | head
# # HELP http_requests_total Requêtes HTTP traitées
# # TYPE http_requests_total counter
# http_requests_total{method="POST",handler="/v1/catalog/graphql",status="200"} 42
```

| Pour… | Ouvrir |
|---|---|
| ajouter une route REST | nouveau contrôleur ici avec `#[Route]` (préfixe `/v1/catalog` pour passer par Traefik) |
| changer le format d'erreur 401 | `GraphQLController.php` |

## 8. Guide de navigation et de maintenance

- Une nouvelle route publique doit commencer par `/v1/catalog` (règle Traefik du `compose.yaml`).
- Une route qui lève `AccessDenied` sans l'intercepter est convertie par `EventListener/AccessDeniedListener`.
- Si Auth est arrêté et le jeton absent du cache Redis, seuls les champs qui appellent Inventory ou Orders
  échouent, avec `extensions.code = DEPENDENCY_UNAVAILABLE` (`Resolvers::serviceHeaders`) ; les autres
  champs répondent.
- Logs : `make logs s=catalog` ; nom d'opération visible dans Jaeger (`graphql.operation.name`).

Liens : [README parent](../README.md) · [README du service](../../README.md)
