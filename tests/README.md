# tests/ : tests transverses (bout en bout)

## 1. Présentation et rôle

Ce dossier regroupe les tests qui **ne portent pas sur un seul module** : ils exercent la pile complète démarrée par
Docker Compose, à travers la gateway, comme le ferait un client. Il contient `e2e/`, les parcours
de bout en bout qui apportent les preuves de sécurité et de Saga demandées par le sujet (401, 403, 201, 402,
idempotence), et `charge/`, le test de charge (latences, intégrité de la base sous charge, quotas, EXPLAIN ANALYZE).

Les tests **unitaires** restent à côté du code qu'ils testent (règle du monorepo : chaque module est autonome) :

| Tests | Où | Lancés par |
|---|---|---|
| Parcours de bout en bout | `tests/e2e/` | `make test-e2e`, job CI `e2e` |
| Charge, intégrité sous charge, quotas, plans d'exécution, délais de bout en bout | `tests/charge/` (scripts `tools/traffic-generator/load_test.py` et `latency_check.py`) | `make load-test`, `make latency-check` |
| Services Python | `services/{auth,orders,inventory,payments,logs}/tests/` | `make test` (auth, orders, payments, logs), job CI `python` (matrice des 6 services) |
| Service PHP (Catalogue) | `services/catalog-service/tests/Unit/` | job CI `php` (`phpunit`) |
| Jobs Spark Structured Streaming (PySpark) | `data/spark-streaming/tests/` | job CI `streaming` (`pytest -q`) |
| Lake (PySpark) | `data/lakehouse/tests/` | job CI `lake` (`pytest`) |
| Contrats | `ci/validate_contracts.py` | `make test`, job CI `contracts-and-secrets` |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["make test-e2e<br/>(machine hôte)"] --> E2E["tests/e2e/test_parcours.py"]
  CI["CI job e2e<br/>(push main, develop)"] --> E2E
  E2E -->|"HTTP :8080"| T["Traefik"]
  T --> AUTH["auth"]
  T --> ORD["orders"]
  T --> INV["inventory"]
  ORD --> CAT["catalog"]
  ORD --> INV
  ORD --> PAY["payments"]
```

Dépendance sortante unique : HTTP vers la gateway (`GATEWAY_URL`). Aucun accès direct aux bases ni à Kafka.

## 3. Structure détaillée

```
tests/
├── README.md
└── e2e/
    ├── README.md
    └── test_parcours.py
```

| Élément | Rôle |
|---|---|
| `e2e/` | Parcours de bout en bout sur la pile lancée ([README](e2e/README.md)) |
| `e2e/test_parcours.py` | 7 tests pytest + 1 fixture (`customer`) |

Pas de `conftest.py` ni de configuration pytest propre : `pytest -q tests/e2e` depuis la racine.

## 4. Fonctionnement technique et fonctionnel

- Les tests sont des **boîtes noires** : ils ne connaissent que l'API publique (`contracts/openapi/`) et les comptes de
  démonstration créés par `seed-auth`.
- Ils créent de vraies données (un client, des commandes) : ils sont faits pour une pile de développement ou de CI,
  jamais pour des données à conserver.
- Le détail des cas est dans [e2e/README.md](e2e/README.md).

## 5. Flux de données et interactions

`pytest` → `httpx` → Traefik (`:8080`, rate limit + ForwardAuth vers Auth) → service → réponse vérifiée par
assertion. Les commandes créées suivent ensuite la chaîne normale (outbox, Debezium, Kafka, Spark Structured Streaming) si le profil
`stream` tourne, mais les tests n'attendent rien de cette partie asynchrone.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `GATEWAY_URL` | Adresse de la gateway | `http://localhost:8080` |
| `DEMO_PASSWORD` | Mot de passe des comptes `<rôle>@watchstore.local` | lu dans `.env` par le `Makefile` |
| `SVC_WEB_API_KEY` | Clé du compte technique `svc-web` | lu dans `.env` par le `Makefile` |

```bash
make up                  # la pile doit tourner (socle suffisant)
pip install pytest httpx # sur la machine
make test-e2e            # = SVC_WEB_API_KEY=... DEMO_PASSWORD=... pytest -q tests/e2e
```

## 7. Exemples pratiques

```text
$ make test-e2e
.......                                                                  [100%]
7 passed in 4.21s
```

Un seul test : `pytest -q tests/e2e -k idempotence` (variables exportées au préalable, voir [e2e/README.md](e2e/README.md)).

## 8. Guide de navigation et de maintenance

- **Nouveau parcours** : une fonction `test_*` dans `e2e/test_parcours.py` (ou un nouveau fichier `e2e/test_*.py`).
- **Nouveau type de test transverse** (charge, contrat contre la pile...) : un nouveau sous-dossier `tests/<type>/` avec
  son README, et une cible dans le `Makefile`.
- **Tests unitaires** : dans le dossier `tests/` du module concerné, pas ici.
- En cas d'échec : `docker compose logs --tail=200` (la CI l'affiche toujours), `make logs s=orders`, ou Grafana / Loki.
- Propriétaire (CODEOWNERS) : `@personne-1` pour `/tests/`.

---
Liens : [README parent](../README.md) · [e2e/](e2e/README.md)
