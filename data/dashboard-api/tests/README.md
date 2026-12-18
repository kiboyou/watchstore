# data/dashboard-api/tests : tests unitaires du service Dashboard

## 1. Présentation et rôle

Tests de la route interne `GET /v1/fraud/customers/{customer_id}`, seule règle métier de ce service lue par un autre
(la boutique `services/shop-service` refuse le paiement d'un client bloqué). Sans PostgreSQL : le pool est remplacé par un double.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["test_fraud.py"] --> MAIN["app/main.py > routers/fraud.py<br/>services/fraud_service.py"]
  TP["test_pipeline.py"] --> PS["services/platform_service.py<br/>pipeline (httpx.MockTransport)"]
  CI["make test / CI (job python)"] --> T
```

Entrant : `make test`, la CI (`.github/workflows/ci.yml`, job `python`). Sortant : aucun service.

## 3. Structure détaillée

```
tests/
├── test_fraud.py
└── test_pipeline.py
```

| Fichier | Rôle |
|---|---|
| `test_fraud.py` | 4 tests : client sans alerte non bloqué (et `FRAUD_BLOCK_MINUTES` passé à la requête SQL) ; alerte `critical` > `blocked` et `blocked_until` = dernière critique + `FRAUD_BLOCK_MINUTES` ; alerte `warning` seule sans blocage ; 403 sans le scope `fraud:read` ou pour le rôle `analyst`. |
| `test_pipeline.py` | 3 tests : requêtes Spark Streaming (`/status`) renvoyées dans `streaming`, triées ; Prometheus et Kafka Connect injoignables listés dans `unavailable` ; driver Spark injoignable ; planning Ofelia traduit. |

## 4. Fonctionnement technique et fonctionnel

- `Pool.fetch` renvoie les alertes du test et retient les paramètres SQL (identifiant client, durée).
- Le principal est injecté par `dependency_overrides[current_principal]` : la vérification du rôle et du scope
  (`require_role("admin", "service_account", scope="fraud:read")`) s'exécute réellement.

## 5. Flux de données et interactions

Requête `TestClient` > `require_role` > `fraud_status` > `Pool.fetch` > `{customer_id, blocked, blocked_until, alerts}`.

## 6. Démarrage et exécution

```bash
cd data/dashboard-api
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q        # 4 passed
```

## 7. Exemples pratiques

```bash
pytest -q -k critique        # règle de blocage seule
```

## 8. Guide de navigation et de maintenance

- Toute modification de la règle de blocage (`fraud_status` de `app/main.py`) doit être reflétée ici, dans le contrat
  `contracts/openapi/dashboard.v1.yaml` et dans `services/shop-service` (qui lit `blocked`).
- Les routes KPI, SSE et `/v1/platform/*` ne sont pas testées ici : utiliser la pile lancée.

---
Liens : [README parent (data/dashboard-api)](../README.md)
