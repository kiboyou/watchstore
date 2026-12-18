# libs/php/watchstore-common : bibliothèque commune des services PHP

## 1. Présentation et rôle

Paquet Composer `watchstore/common` (espace de noms `WatchStore\Common\`) : les briques transverses que
tout service PHP de WatchStore doit partager avec les services Python, **sans rien de métier** :

- vérification des JWT RS256 émis par Auth et contrôle des rôles et scopes (`JwtVerifier`, `Principal`,
  `AccessDenied`) ;
- logs JSON au format commun `contracts/logs/log_record.schema.json` (`JsonLogFormatter`) ;
- client HTTP résilient pour les appels entre services : timeout, retry, disjoncteur Ganesha dans Redis,
  propagation de trace (`ResilientClient`).

C'est le pendant de `libs/python/watchstore_common` (mêmes règles JWT, même format de logs, mêmes
principes de résilience, ADR-010, ADR-012, ADR-013). Seul utilisateur aujourd'hui : `services/catalog-service`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  CAT["services/catalog-service<br/>(composer : dépôt path)"] -->|"require watchstore/common"| LIB["watchstore-common"]
  IMG["services/catalog-service<br/>COPY libs/php /libs/php"] --> LIB
  LIB -->|"clé publique PEM"| SEC["secrets/jwt_public.pem"]
  LIB -->|"HTTP + traceparent"| SVC["inventory, orders"]
  LIB -->|"état du disjoncteur"| REDIS[("Redis")]
  LIB -->|"JSON stdout"| FB["Fluent Bit → Loki, Kafka audit"]
  AUTH["auth (émetteur des JWT)"] -.->|"iss watchstore-auth, RS256"| LIB
```

Entrant : les services PHP qui en dépendent. Sortant : HTTP vers les services appelés, Redis (Ganesha),
sortie standard (logs), API OpenTelemetry (spans).

## 3. Structure détaillée

```
watchstore-common/
├── composer.json
└── src/
    ├── AccessDenied.php
    ├── JsonLogFormatter.php
    ├── JwtVerifier.php
    ├── Principal.php
    └── ResilientClient.php
```

| Fichier / dossier | Rôle |
|---|---|
| `composer.json` | **Configuration** : nom `watchstore/common`, type `library`, PHP ≥ 8.3, `firebase/php-jwt` ^7, `symfony/http-client` et `http-foundation` ^7.1, `ackintosh/ganesha` ^3.1, `monolog/monolog` ^3.7, `open-telemetry/api` ^1.1 ; autoload PSR-4 `WatchStore\Common\` → `src/`. |
| `src/` | Les cinq classes : [src/README.md](src/README.md). |

## 4. Fonctionnement technique et fonctionnel

| Mécanisme | Règle |
|---|---|
| JWT | RS256 avec la clé **publique** ; `iss = watchstore-auth`, `aud` contient `watchstore`, `exp`, `sub` et `roles` présents, expiration contrôlée ; sinon 401 (`missing_token`, `expired_token`, `invalid_token`, `invalid_claims`). |
| Rôles | au moins un rôle commun avec la liste autorisée, sinon 403 `role_not_allowed` ; scope exigé seulement d'un `service_account` (403 `scope_missing`). |
| Audit | chaque refus → log `access_denied`, `category=audit`, avec `http_code`, `reason`, `user_sub`, `method`, `path`. |
| Logs | `{ts, level, service, language: "php", category, msg, trace_id}` + contexte, une ligne par log. |
| Résilience | timeout 2 s (durée max 4 s), 2 retries (`RetryableHttpClient`), disjoncteur Ganesha « rate » : 50 % d'échecs sur 30 s dès 5 appels, demi-ouvert après 15 s ; état dans Redis ; 5xx et absence de réponse = échec, 4xx = succès ; exception de code 503 si circuit ouvert. |
| Traces | span CLIENT par appel sortant et en-tête `traceparent` injecté (inerte si aucun SDK n'est enregistré). |

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant S as Service PHP
  participant J as JwtVerifier
  participant RC as ResilientClient
  participant R as Redis
  participant T as Service cible
  S->>J: verify(Authorization)
  J-->>S: Principal (ou AccessDenied + log audit)
  S->>RC: request(GET, /v1/...)
  RC->>R: disjoncteur disponible ?
  RC->>T: HTTP + traceparent (retry si besoin)
  T-->>RC: réponse
  RC->>R: succès / échec
  RC-->>S: ResponseInterface (ou exception 503)
```

## 6. Démarrage et exécution

Pas d'exécution autonome. Inclusion dans un service :

```json
"require": { "watchstore/common": "*@dev" },
"repositories": [{ "type": "path", "url": "../../libs/php/watchstore-common", "options": { "symlink": false } }]
```

Dans l'image `services/catalog-service`, la bibliothèque est copiée sous `/libs/php` et le chemin
`../../libs/php` du `composer.json` du service est réécrit en `/libs/php` avant `composer install`.
La CI (`job php`) se déclenche aussi quand `libs/php/**` change (PHPStan niveau 6 sur `services/catalog-service/src` et PHPUnit du catalogue).

Variables : aucune lue par la bibliothèque ; le service les fournit en arguments (clé publique lue depuis
`JWT_PUBLIC_KEY_PATH`, URL `INVENTORY_URL` / `ORDERS_URL`, connexion `REDIS_HOST`).

## 7. Exemples pratiques

Câblage dans `services/catalog-service/config/services.yaml` :

```yaml
WatchStore\Common\JwtVerifier:
  arguments: { $publicKeyPem: '%env(file:JWT_PUBLIC_KEY_PATH)%' }
app.client.inventory:
  class: WatchStore\Common\ResilientClient
  arguments: ['inventory', '%env(INVENTORY_URL)%', '@Redis']
```

Usage :

```php
$principal = $jwt->verify($request->headers->get('Authorization'), 'GET', '/v1/x');
$jwt->requireRole($principal, ['admin', 'service_account'], 'inventory:init');
$rows = $inventory->request('GET', '/v1/inventory/WS-000001', ['headers' => $headers])->toArray();
```

Démonstration du disjoncteur : `make chaos-stock` (Inventory arrêté 60 s) ; côté catalogue, les champs
`stock` échouent puis le circuit s'ouvre (clés Ganesha dans Redis).

## 8. Guide de navigation et de maintenance

- Ne rien ajouter de métier : seulement ce qui doit être identique dans tous les services PHP.
- Toute règle changée ici doit l'être aussi dans `libs/python/watchstore_common` (mêmes JWT, mêmes logs).
- Typer les tableaux en `@param` / `@return` comme dans le catalogue : la CI n'analyse avec PHPStan que
  `services/catalog-service/src`, pas ce paquet.
- Après modification : reconstruire les images PHP (`make restart s=catalog`), la bibliothèque est copiée
  dans l'image.
- Différence avec Python : le disjoncteur PHP est « au taux » (Ganesha ne gère pas la stratégie « count »
  avec Redis) et ne publie pas de métrique `circuit_breaker_state`.

Liens : [README parent](../README.md) · [src](src/README.md) · [service catalog](../../../services/catalog-service/README.md)
