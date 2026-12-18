# services/auth-service/tests : tests unitaires d'Auth

## 1. Présentation et rôle

Tests rapides, sans PostgreSQL, sans Redis et sans réseau. Ils prouvent que le jeton émis par Auth est accepté par la
bibliothèque commune de tous les services Python, qu'il ne contient pas de donnée sensible, que bcrypt est compatible
avec le format PHP et que la limitation des tentatives fonctionne.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["test_auth_unit.py"] --> TOK["app/security/tokens.py"]
  T --> PWD["app/security/passwords.py"]
  T --> RL["app/security/ratelimit.py"]
  T --> SEC["watchstore_common.security<br/>(JwtVerifier)"]
  CI["make test / CI (job python)"] --> T
```

Entrant : `make test`, la CI (`.github/workflows/ci.yml`, job `python`). Sortant : aucun service ; clés RSA générées en mémoire.

## 3. Structure détaillée

```
tests/
└── test_auth_unit.py
```

| Fichier | Rôle |
|---|---|
| `test_auth_unit.py` | 5 tests : jeton accepté par `JwtVerifier` et claims minimaux (`exp - iat = 900`, pas d'`email`) ; 401 sans jeton et `expired_token` ; bcrypt `$2b$` et `$2y$` ; `LoginRateLimiter` (3 essais autorisés, 4e refusé) avec un `FakeRedis` ; clé de limitation de `/v1/auth/login` sur l'IP de `X-Forwarded-For` avec le `FORWARDED_ALLOW_IPS` de `../compose.yaml` appliqué par `ProxyHeadersMiddleware` d'uvicorn (limiteur factice qui refuse : 429 sans base). |

## 4. Fonctionnement technique et fonctionnel

- Fixture `keys` (portée module) : paire RSA 2048 générée par `cryptography`.
- `_request()` fabrique une `starlette.requests.Request` avec ou sans en-tête `Authorization`.
- `FakeRedis` implémente seulement `incr` et `expire` ; `_Limiter` remplace `app.state.limiter` (lifespan non lancé).
- Le test asynchrone tourne grâce à `asyncio_mode = "auto"` (`../pyproject.toml`).

## 5. Flux de données et interactions

`TokenIssuer(priv).issue()` > jeton > `JwtVerifier(pub)(request)` > `Principal` ou `ApiError(401)`.

## 6. Démarrage et exécution

```bash
cd services/auth-service
pip install -e ../../libs/python/watchstore_common bcrypt redis pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q        # 5 passed
make test                                       # depuis la racine : tous les services Python + contrats
```

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | Évite la lecture d'une vraie clé si un module crée l'application | `/dev/null` dans `make test` et la CI |

## 7. Exemples pratiques

```bash
pytest -q -k limitation      # un seul test
pytest -q -x                  # s'arrêter au premier échec
```

Sans installation de la bibliothèque : `PYTHONPATH=../../libs/python/watchstore_common/src JWT_PUBLIC_KEY_PATH=/dev/null pytest -q`.

## 8. Guide de navigation et de maintenance

- Un nouveau claim obligatoire ou une nouvelle règle de jeton : ajouter un test ici (et dans `libs/python` si la règle
  de vérification change).
- `ModuleNotFoundError: watchstore_common` : la bibliothèque commune n'est pas installée (voir ci-dessus).
- Les routes (base, Redis réels) sont couvertes par les tests de bout en bout `tests/e2e` (`make test-e2e`).

---
Liens : [README parent (services/auth-service)](../README.md)
