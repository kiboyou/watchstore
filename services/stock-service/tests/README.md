# services/stock-service/tests : tests unitaires du service Stock

## 1. Présentation et rôle

Tests pytest de la tâche de fond qui libère les réservations expirées, de l'utilitaire de tâches
périodiques (`watchstore_common.periodic`) et de `POST /v1/reservations` face à deux requêtes simultanées avec la
même `Idempotency-Key`. Ils tournent **sans base** (pool, connexion et `close_reservation` remplacés par des doubles). Lancés par la CI (job `python`, service `inventory`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PY["pytest"] --> T["test_expiry.py"] & TR["test_reservations.py"]
  T -->|"monkeypatch close_reservation<br/>Pool factice"| MAIN["app/main.py + services/reservation_service.py<br/>expire_reservations"]
  TR -->|"TestClient + connexion factice<br/>(UniqueViolationError)"| RES["routers/reservations.py<br/>services/reservation_service.py reserve"]
  T --> PER["watchstore_common.periodic<br/>start_periodic / stop_periodic"]
  CI["CI .github/workflows/ci.yml"] --> PY
```

## 3. Structure détaillée

```
tests/
├── test_expiry.py
└── test_reservations.py
```

| Fichier | Rôle |
|---|---|
| `test_expiry.py` | `Pool` factice qui vérifie la requête SQL (`status = 'active'`, `expires_at < now()`) et la taille de lot ; 3 tests : libération qui continue après une erreur et ne compte que les `expired` ; tâche périodique qui survit aux erreurs ; tâche désactivée si l'intervalle vaut 0. |
| `test_reservations.py` | `TestClient`, principal injecté (`svc-orders`, scope `inventory:reserve`), connexion factice qui simule la course (clé absente à la première lecture, `INSERT` en échec sur `reservations_idem_key_key`) ; 2 tests : 200 avec la réservation déjà enregistrée et aucune ligne réservée ; une autre violation d'unicité n'est pas masquée (500). |

## 4. Fonctionnement technique et fonctionnel

`fake_close` simule trois cas : exception (verrou), réservation confirmée entre-temps (statut `confirmed`
renvoyé) et expiration réussie ; `expire_reservations()` doit renvoyer 1 et avoir tenté les trois. Le test
de `start_periodic` utilise un intervalle de 10 ms et vérifie au moins 3 exécutions malgré une première erreur.

## 5. Flux de données et interactions

Lignes factices `{reservation_id, order_id}` → `expire_reservations()` → `close_reservation` remplacé → compteur
renvoyé et appels enregistrés (`seen`) comparés aux attentes.

## 6. Démarrage et exécution

```bash
cd services/stock-service
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q          # 5 tests
```

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | lue à l'import de `app.main` (contenu non utilisé) | forcée au fichier de test si absente |

Attention : `make test` à la racine ne lance pas ce dossier (boucle `auth orders payments logs`).

## 7. Exemples pratiques

```bash
pytest -q -k periodique          # seulement les tests de la tâche périodique
```

Pour tester une nouvelle règle de `close_reservation` (sans base), suivre le modèle `fake_close` ; un test SQL réel
demanderait une base PostgreSQL (non prévu ici, couvert par `tests/e2e`).

## 8. Guide de navigation et de maintenance

- Si la requête de `expire_reservations` change, adapter les `assert` du `Pool` factice.
- Seule la course sur la clé d'idempotence de `POST /v1/reservations` a un test unitaire ; la réservation et la
  compensation sont vérifiées de bout en bout par `tests/e2e/test_parcours.py` (stock inchangé après un paiement
  refusé). Si la contrainte UNIQUE de `idem_key` est renommée dans `02_inventory.sql`, adapter `IDEM_CONSTRAINT`.

---

Liens : [README parent (services/stock-service)](../README.md) · [app](../app/README.md)
