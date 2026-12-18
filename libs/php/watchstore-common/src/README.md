# libs/php/watchstore-common/src : classes de la bibliothèque `WatchStore\Common`

## 1. Présentation et rôle

Code source de la bibliothèque commune PHP (autoload PSR-4 `WatchStore\Common\` → `src/`). Cinq classes,
regroupées en trois responsabilités : sécurité (JWT, rôles), logs JSON au format commun, appels HTTP
résilients entre services.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph Sécurité
    JV["JwtVerifier"] --> P["Principal"]
    JV --> AD["AccessDenied"]
  end
  JLF["JsonLogFormatter"]
  RC["ResilientClient"]
  JV -->|"LoggerInterface : access_denied"| JLF
  CAT["services/catalog-service<br/>GraphQLController, SchemaFactory,<br/>Resolvers, monolog.yaml"] --> JV & JLF & RC
  RC -->|"HTTP"| SVC["inventory, orders"]
  RC -->|"Ganesha"| R[("Redis")]
  JLF -->|"stdout"| FB["Fluent Bit"]
```

## 3. Structure détaillée

```
src/
├── AccessDenied.php
├── JsonLogFormatter.php
├── JwtVerifier.php
├── Principal.php
└── ResilientClient.php
```

| Fichier | Rôle |
|---|---|
| `JwtVerifier.php` | `verify(?string $authorizationHeader, $method, $path): Principal` (RS256, `exp`, `iss`, `aud`, `sub`, `roles`) ; `requireRole(Principal, array $roles, ?string $scope, $method, $path)` ; journalise chaque refus. |
| `Principal.php` | Objet immuable `sub`, `roles`, `scopes` ; `hasAnyRole()`, `hasScope()`. |
| `AccessDenied.php` | Exception `httpCode` (401/403) + `reason` ; `errorCode()` → `UNAUTHENTICATED` / `FORBIDDEN`. |
| `JsonLogFormatter.php` | Formateur Monolog (`JsonFormatter`) : ligne JSON au format commun, `language=php`, `trace_id` du span courant. |
| `ResilientClient.php` | `request($method, $url, $options)` : `RetryableHttpClient` + disjoncteur Ganesha Redis + span CLIENT + `traceparent`. |

## 4. Fonctionnement technique et fonctionnel

- `JwtVerifier::verify` : en-tête absent ou sans `Bearer ` → 401 `missing_token` ; jeton expiré →
  `expired_token` ; signature ou format invalide, ou `exp` absent (exigé comme côté Python) → `invalid_token` ;
  `iss`/`aud`/`sub`/`roles` incorrects → `invalid_claims`.
- `requireRole` : 403 `role_not_allowed`, ou `scope_missing` si un `service_account` n'a pas le scope demandé.
- `deny()` écrit `access_denied` (`category=audit`) puis lève `AccessDenied`.
- `JsonLogFormatter` : `level` en minuscules (nom Monolog), `category` lue dans le contexte (`app` sinon) ;
  le contexte est fusionné après les champs communs, qui ne peuvent donc pas être écrasés.
- `ResilientClient` : circuit ouvert → `RuntimeException("<cible> indisponible (circuit ouvert)", 503)` ;
  pas de réponse → `RuntimeException("<cible> ne répond pas", 503)` et échec compté ; 5xx → échec compté mais
  réponse renvoyée ; < 500 → succès.

## 5. Flux de données et interactions

1. Le service passe l'en-tête `Authorization` à `JwtVerifier`, obtient un `Principal`.
2. Pour chaque champ ou route protégé, `requireRole` compare les rôles du `Principal`.
3. Les appels sortants passent par `ResilientClient`, qui consulte et met à jour l'état du circuit dans Redis.
4. Tous les logs (dont les refus) sortent en JSON par `JsonLogFormatter`.

## 6. Démarrage et exécution

Pas d'exécution propre ; voir [le README de la bibliothèque](../README.md). Dépendances : `firebase/php-jwt`,
`symfony/http-client`, `ackintosh/ganesha`, `monolog/monolog`, `open-telemetry/api`, extension `redis`
(fournie par l'image `services/catalog-service`).

| Paramètre (constructeur) | Rôle | Défaut |
|---|---|---|
| `JwtVerifier` `$issuer`, `$audience` | claims attendus | `watchstore-auth`, `watchstore` |
| `ResilientClient` `$timeoutS` | timeout (durée max = 2 × timeout) | `2.0` |
| `ResilientClient` `$maxRetries` | nouvelles tentatives | `2` |
| `ResilientClient` `$failureThreshold` | appels minimum dans la fenêtre de 30 s | `5` |
| `ResilientClient` `$resetTimeoutS` | délai avant demi-ouverture | `15` |

## 7. Exemples pratiques

Log produit par un refus de rôle :

```json
{"ts":"2026-11-04T10:12:03+01:00","level":"warning","service":"catalog","language":"php","category":"audit",
 "msg":"access_denied","trace_id":"…","http_code":403,"reason":"role_not_allowed","user_sub":"…",
 "method":"GRAPHQL","path":"Mutation.deleteProduct"}
```

Retrouver ces refus : `make logs s=catalog | grep access_denied`, ou `GET /v1/audit?action=access_denied` (admin,
profil `stream`).

| Pour… | Ouvrir |
|---|---|
| ajouter un claim obligatoire | `JwtVerifier::verify` (et `security.py` côté Python) |
| changer un champ des logs | `JsonLogFormatter::format` (et le contrat de logs) |
| régler le disjoncteur | `ResilientClient::__construct` ou les arguments du service |

## 8. Guide de navigation et de maintenance

- Garder des PHPDoc exacts : la CI ne lance PHPStan (niveau 6) que sur `services/catalog-service/src`, ces classes
  y sont lues pour leurs types mais ne sont pas analysées elles-mêmes.
- Garder `AccessDenied::reason` court et stable : il est affiché au client et sert de filtre dans l'audit.
- `exp` : firebase/php-jwt ne le contrôle que s'il est présent ; `JwtVerifier::verify` exige donc sa présence
  lui-même (401 `invalid_token`), comme l'option `require` de PyJWT. Testé par
  `services/catalog-service/tests/Unit/JwtVerifierTest.php`.
- Piège : les niveaux Monolog `notice`, `alert`, `emergency` sortent tels quels mais ne figurent pas dans
  l'enum `level` du contrat de logs.

Liens : [README parent](../README.md)
