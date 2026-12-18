# services/shop-service/tests : tests unitaires du service Shop (boutique)

## 1. Présentation et rôle

Tests des règles métier de la boutique sans PostgreSQL ni services internes : les clients `ResilientClient`
(`orders`, `catalog`, `inventory`, `dashboard`) et le pool asyncpg sont remplacés par des doubles. S'y ajoute le
comportement de `ServiceTokenProvider` (bibliothèque commune) quand Auth est arrêté.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["test_shop.py"] --> MAIN["app/main.py<br/>(TestClient, lifespan non lancé)"]
  T --> RL["app/security/rate_limit.py<br/>(_hits, _purge)"]
  T --> PWD["app/security/passwords.py"]
  T --> ST["watchstore_common.service_token"]
  MAIN -.->|"doubles Fake / Pool"| X["orders, catalog, inventory,<br/>dashboard, PostgreSQL"]
  CI["make test / CI (job python)"] --> T
```

Entrant : `make test`, la CI (`.github/workflows/ci.yml`, job `python`). Sortant : aucun service (le test du jeton de
service vise un port local fermé, `127.0.0.1:9`).

## 3. Structure détaillée

```
tests/
└── test_shop.py
```

| Fichier | Rôle |
|---|---|
| `test_shop.py` | 15 tests : fraude (403 `PAYMENT_BLOCKED` sans appel à la Saga) ; commande payée (client créé si inconnu, `Idempotency-Key: web-<checkout_id>`) ; traduction des réponses de la Saga (402 > `PAYMENT_REFUSED`, 409 > code d'Orders, autre 4xx > 502 `ORDER_ERROR`) ; limite par e-mail (429 au 9e essai) ; purge des clés inactives de `_hits` (`app/security/rate_limit.py`) ; suivi et historique au-delà de 100 commandes (pages suivies par `next_cursor`) ; référence inconnue 404 ; historique sans session 401 ; catalogue en erreur 502 ; produit inactif 404 et somme du stock disponible ; scrypt ; Auth arrêté > `ApiError` 503 `DEPENDENCY_UNAVAILABLE`. |

## 4. Fonctionnement technique et fonctionnel

- `Fake(handler)` imite `ResilientClient.request` : le handler reçoit `(méthode, url, kw)` et renvoie `(statut, corps)` ;
  chaque appel est journalisé dans `calls` (vérification des URL, de la clé d'idempotence, du curseur).
- `_orders()` répond à `GET/POST /v1/customers` ; `_paged(total, ref_at)` simule `GET /v1/orders` par pages de 100
  avec `next_cursor`.
- La fixture `client` vide `_hits` (limite de débit) et pose un Dashboard qui ne bloque pas.

## 5. Flux de données et interactions

Requête `TestClient` > route `/api/...` > `limit` > doubles (`Fake`, `Pool`) > réponse JSON ou erreur au format commun.

## 6. Démarrage et exécution

```bash
cd services/shop-service
pip install -e ../../libs/python/watchstore_common -r requirements.txt pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q        # 15 passed
```

## 7. Exemples pratiques

```bash
pytest -q -k fraude          # blocage avant paiement
pytest -q -k suivi           # pagination du suivi de commande
```

## 8. Guide de navigation et de maintenance

- Toute nouvelle règle de `checkout` (code d'erreur, appel interne) : ajouter un cas ici et mettre à jour
  `contracts/openapi/shop.v1.yaml` puis `make gen`.
- Les comptes clients (INSERT, sessions réelles) et Stripe ne sont pas testés ici : utiliser la pile lancée.

---
Liens : [README parent (services/shop-service)](../README.md)
