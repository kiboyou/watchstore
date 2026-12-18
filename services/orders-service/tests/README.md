# services/orders-service/tests : tests unitaires du service Commandes

## 1. Présentation et rôle

Tests pytest du service orders, exécutés **sans base ni réseau** : la Saga, l'idempotence, la
réconciliation, la machine à états manuelle, la route `PATCH /v1/orders/{id}/status` et la pagination par curseur
de `GET /v1/orders`. Ils tournent en CI
(job `python`, matrice par service) et via `make test`. Le parcours réel sur la pile est couvert par
`tests/e2e/` à la racine.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PY["pytest<br/>(asyncio_mode=auto)"] --> TS["test_saga.py"] & TA["test_status_api.py"] & TL["test_list_api.py"]
  TS -->|"doubles FakeClient / FakePool<br/>monkeypatch repository"| SAGA["app/services/saga.py<br/>app/repositories/order_repository.py"]
  TA -->|"TestClient + dependency_overrides"| MAIN["app/main.py<br/>routers + services/order_service.py"]
  TL -->|"TestClient + Pool factice (tri en Python)"| MAIN
  CI["CI .github/workflows/ci.yml<br/>make test"] --> PY
```

Entrant : pytest (CI, `make test`, développeur). Sortant : import du paquet `app` (rendu possible par
`pythonpath = ["."]` dans `pyproject.toml`) et de `watchstore_common`.

## 3. Structure détaillée

```
tests/
├── test_list_api.py      GET /v1/orders (pagination par curseur, filtres)
├── test_saga.py          Saga, idempotence, réconciliation, transitions manuelles
└── test_status_api.py    PATCH /v1/orders/{id}/status (HTTP, rôles, validation)
```

| Fichier | Rôle |
|---|---|
| `test_saga.py` | `FakeClient` (routes par préfixe d'URL, la plus longue gagne), `FakePool` (verrou consultatif simulé), fixture `env` remplaçant les fonctions de `app.repositories.order_repository`. Tests : paiement refusé → release + `payment_failed` ; paiement accepté → confirm + 201 ; confirm en échec → 202 ; stock insuffisant → `cancelled` 409 ; 4xx inattendu du Stock → `cancelled` 502 sans paiement ; 4xx inattendu du Paiement → release + `payment_failed` 502 ; rejeux (402, 409), requête en cours, clé réutilisée, requête concurrente ; réconciliation (payé, réservation expirée, refusé, sans paiement, Payments injoignable, continuité après erreur, sans verrou) ; transitions autorisées / interdites. |
| `test_list_api.py` | `TestClient`, `Pool` factice qui applique le curseur et le tri `created_at`, `order_id` décroissants : parcours complet en pages de 2 sans doublon ni oubli (dates égales départagées par `order_id`), `next_cursor` nul en dernière page, `customer_id` et curseur transmis au SQL, 422 `INVALID_CURSOR`. |
| `test_status_api.py` | `TestClient` sur `app.main.app`, principal injecté (`current_principal`) : 200 pour `logistics`, 409 transition interdite, 422 `REASON_REQUIRED`, 422 statut hors contrat, 403 pour `analyst`. |

Pas de `conftest.py` ni de `__init__.py` : chaque fichier est autonome.

## 4. Fonctionnement technique et fonctionnel

- Les clients HTTP résilients sont remplacés par `FakeClient` qui enregistre les appels (`calls`) :
  on vérifie par exemple qu'un refus déclenche bien `POST .../release`.
- La fixture `env` mémorise transitions (`status`, `reason`, `response_code`, `only_from`), réponses
  figées et identifiants attachés : on vérifie que la finalisation se fait uniquement depuis `pending`.
- `_seen()` fabrique une ligne `idempotency_keys` avec la même empreinte SHA-256 que la Saga.
- `JWT_PUBLIC_KEY_PATH` est forcé vers le fichier de test lui-même : `create_app` lit une clé mais le
  principal est injecté, la signature n'est jamais vérifiée.

## 5. Flux de données et interactions

Requête `CreateOrderRequest` construite par `order_request()` → `OrderSaga.run` → appels aux doubles →
assertions sur le `SagaResult` et sur l'état enregistré par `env`. Pour l'API : requête HTTP de
`TestClient` → route FastAPI → `repository` remplacé → réponse JSON vérifiée.

## 6. Démarrage et exécution

```bash
cd services/orders-service
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q        # 40 tests
make test                                      # depuis la racine
```

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | lue par `create_app` à l'import de `app.main` | forcée au fichier de test si absente |
| `OTEL_SDK_DISABLED` | optionnelle : évite les messages d'export de traces vers `otel-collector:4317` hors Docker | non définie |

## 7. Exemples pratiques

```bash
pytest -q tests/test_saga.py -k "rejeu or requete"      # idempotence seulement
pytest -q tests/test_saga.py -k reconcile                # réconciliation
pytest -q tests/test_status_api.py -v                    # route PATCH
pytest -q tests/test_list_api.py -v                      # pagination de GET /v1/orders
```

| Pour tester... | Ouvrir |
|---|---|
| une nouvelle branche de la Saga | `test_saga.py`, section « Saga » (`make_saga`, `resp`) |
| une nouvelle règle de transition | `test_saga.py`, `test_transitions_autorisees` / `_interdites` |
| un contrôle de rôle sur une route | `test_status_api.py`, fixture `client` (`role["value"]`) |

## 8. Guide de navigation et de maintenance

- Une nouvelle fonction de `repository` appelée par la Saga doit être ajoutée aux doubles de la fixture
  `env`, sinon le test tente d'utiliser `FakeConn`.
- Les routes de `FakeClient` sont des préfixes : déclarer `.../confirm` en plus de `/v1/reservations`.
- Échec en CI : la sortie du job `python (orders)` dans GitHub Actions.

---

Liens : [README parent (services/orders-service)](../README.md) · [app](../app/README.md)
