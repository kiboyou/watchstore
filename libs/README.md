# libs : bibliothèques communes Python et PHP

## 1. Présentation et rôle

`libs/` regroupe le code **transverse** partagé par les microservices, une bibliothèque par langage. Règle : rien de
métier ici (pas de commande, de stock ni de produit), seulement ce que chaque service doit faire de la même manière :
vérifier un JWT et un rôle, écrire des logs JSON au format commun, appeler un autre service de façon résiliente.
Les deux bibliothèques appliquent les **mêmes règles** pour que Python et PHP se comportent pareil (mêmes claims JWT,
mêmes refus 401/403 journalisés en audit, même format de log).

| Bibliothèque | Langage | Paquet / espace de noms | Utilisée par |
|---|---|---|---|
| [`python/watchstore_common`](python/README.md) | Python ≥ 3.12 | `watchstore-common` / `watchstore_common` | orders, inventory, payments, auth, dashboard, logs |
| [`php/watchstore-common`](php/README.md) | PHP ≥ 8.3 | `watchstore/common` / `WatchStore\Common\` | catalog |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph libs
    PY["python/watchstore_common"]
    PHP["php/watchstore-common"]
  end
  PY --> ORD["orders"] & INV["inventory"] & PAY["payments"] & AUTH["auth"] & DASH["dashboard"] & LOGS["logs"]
  PHP --> CAT["catalog"]
  C["contracts/<br/>logs, events, openapi"] -.->|"formats respectés"| PY
  C -.-> PHP
  PY & PHP -->|"logs JSON"| FB["Fluent Bit > Loki / Kafka audit"]
  PY & PHP -->|"vérifient les JWT émis par"| AUTH
```

| Sens | Qui / quoi | Comment |
|---|---|---|
| Entrant | Dockerfile des services Python (installent chaque `libs/python/*/pyproject.toml`) et `services/catalog-service` (dépôt Composer `path`) | Construction d'image |
| Entrant | `services/catalog-service/composer.json` (`"watchstore/common": "*@dev"`, dépôt `../../libs/php/watchstore-common`) | Composer |
| Sortant | Formats de `contracts/logs/log_record.schema.json`, `contracts/events/event_envelope.schema.json`, erreurs de `contracts/openapi` | Conventions |

## 3. Structure détaillée

```
libs/
├── README.md
├── python/
│   ├── README.md
│   └── watchstore_common/
│       ├── README.md
│       ├── pyproject.toml
│       └── src/watchstore_common/   app_factory, errors, events, logs, periodic,
│                                    resilience, security, service_token, telemetry
└── php/
    ├── README.md
    └── watchstore-common/
        ├── README.md
        ├── composer.json
        └── src/                     AccessDenied, JsonLogFormatter, JwtVerifier,
                                     Principal, ResilientClient
```

| Élément | Rôle |
|---|---|
| `python/` | Bibliothèques Python ; aujourd'hui une seule, `watchstore_common`. |
| `python/watchstore_common/pyproject.toml` | **Config** de paquet (hatchling) et dépendances communes à tous les services Python. |
| `python/watchstore_common/src/watchstore_common/` | Code (9 modules, voir son README). |
| `php/watchstore-common/composer.json` | **Config** Composer : PHP 8.3, firebase/php-jwt, Symfony HttpClient, Ganesha, Monolog, API OpenTelemetry ; autoload PSR-4 `WatchStore\Common\` > `src/`. |
| `php/watchstore-common/src/AccessDenied.php` | Exception 401/403 (`errorCode()` > `UNAUTHENTICATED` / `FORBIDDEN`). |
| `php/watchstore-common/src/JwtVerifier.php` | Vérification RS256, `iss`, `aud`, `sub`, `roles` ; `requireRole()` avec scope ; refus journalisés. |
| `php/watchstore-common/src/Principal.php` | Identité (`sub`, `roles`, `scopes`). |
| `php/watchstore-common/src/JsonLogFormatter.php` | Formateur Monolog au format de log commun (`language = php`). |
| `php/watchstore-common/src/ResilientClient.php` | Client HTTP : timeout, retry Symfony, disjoncteur Ganesha (stratégie « taux ») dont l'état est dans Redis, propagation `traceparent`. |

## 4. Fonctionnement technique et fonctionnel

Correspondance des briques entre les deux langages :

| Besoin | Python (`watchstore_common`) | PHP (`WatchStore\Common`) |
|---|---|---|
| Vérifier le JWT, contrôler rôle et scope | `security.JwtVerifier`, `require_role` | `JwtVerifier::verify`, `requireRole` |
| Identité | `security.Principal` | `Principal` |
| Refus 401/403 | `errors.ApiError` + log `access_denied` (audit) | `AccessDenied` + log (audit) |
| Logs JSON | `logs.JsonFormatter`, `log()` | `JsonLogFormatter` |
| Client résilient | `resilience.ResilientClient` (état en mémoire) | `ResilientClient` (état dans Redis) |
| Jeton de compte technique | `service_token.ServiceTokenProvider` | dans le service : `services/catalog-service/src/Infra/ServiceToken.php` |
| Outbox, tâches périodiques, création d'app, télémétrie | `events`, `periodic`, `app_factory`, `telemetry` | sans équivalent (le catalogue n'a pas d'outbox : Debezium lit MongoDB) |

## 5. Flux de données et interactions

Requête entrante > vérification JWT (bibliothèque) > code métier du service > appel sortant résilient (bibliothèque) >
log JSON (bibliothèque) > Fluent Bit. Écriture métier > `write_outbox` (Python) > table `outbox` > Debezium > Kafka.

## 6. Démarrage et exécution

Les bibliothèques ne se lancent pas seules ; elles sont installées dans les images.

```bash
pip install -e libs/python/watchstore_common          # développement / tests d'un service Python
ruff check libs/python                                  # lint (règles de ruff.toml)
cd services/catalog-service && composer install                 # installe libs/php/watchstore-common (dépôt path)
vendor/bin/phpstan analyse src --level=6                # analyse du catalogue (et de la bibliothèque utilisée)
```

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | Clé publique lue par les deux vérificateurs | `/run/secrets/jwt_public.pem` |
| `OTLP_ENDPOINT` | Collecteur de traces (Python) | `otel-collector:4317` |
| `LOG_LEVEL`, `SERVICE_NAME` | Niveau et nom dans les logs | `INFO`, nom du service |

## 7. Exemples pratiques

```python
from watchstore_common.security import require_role

@app.get("/v1/exemple", dependencies=[require_role("admin", "analyst")])
async def exemple(): ...
# sans jeton : 401 {"code":"UNAUTHENTICATED","message":"missing_token","trace_id":"..."}
```

| Pour… | Ouvrir |
|---|---|
| Changer une règle de vérification du jeton | `python/.../security.py` **et** `php/watchstore-common/src/JwtVerifier.php` |
| Changer le format de log | `contracts/logs/`, `python/.../logs.py`, `php/.../JsonLogFormatter.php`, `observability/fluent-bit/` |
| Régler un disjoncteur | configuration du service appelant (ex. `services/orders-service/app/config.py`) |

## 8. Guide de navigation et de maintenance

- Toute règle de sécurité ou de format modifiée d'un côté doit l'être de l'autre (les deux bibliothèques sont jumelles).
- Après modification de `libs/python`, reconstruire **toutes** les images Python (`make build`), car chacune la copie.
- La CI lance `ruff check services/<svc> libs/python` et les tests de chaque service Python dès que `libs/python/**`
  change ; `libs/php/**` déclenche PHPStan niveau 6 et PHPUnit du catalogue.
- Ne pas ajouter de dépendance lourde : elle est installée dans tous les services du langage.

---
Liens : [README parent](../README.md) · [python/](python/README.md) · [php/](php/README.md) · [php/watchstore-common/](php/watchstore-common/README.md)
