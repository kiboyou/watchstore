# services/logs-service/tests : tests unitaires du service Logs

## 1. Présentation et rôle

Tests des fonctions pures du service, sans Loki, sans Kafka et sans PostgreSQL : construction sûre du LogQL, refus des
injections, masquage des données sensibles et détection d'une falsification du journal d'audit. S'y ajoutent les routes
`/v1/logs/*` face à un Loki simulé (`httpx.MockTransport`) : codes d'erreur et lien Jaeger.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["test_logs_unit.py"] --> LQ["app/services/logql.py"]
  T --> MSK["app/security/masking.py"]
  T --> AC["app/services/audit_chain.py"]
  TR["test_loki_routes.py"] --> MAIN["app/main.py<br/>(Loki simulé)"]
  CI["make test / CI (job python)"] --> T
```

Entrant : `make test`, CI. Sortant : aucun service externe.

## 3. Structure détaillée

```
tests/
├── test_logs_unit.py
└── test_loki_routes.py
```

| Fichier | Rôle |
|---|---|
| `test_logs_unit.py` | 7 tests : requête LogQL attendue pour des filtres valides ; 4 filtres refusés (injection dans `service`, niveau `panic`, `trace_id` invalide, catégorie inconnue) ; masquage (email, Bearer, JWT, carte, mot de passe ; `@watchstore.local` conservé) ; chaîne d'audit valide puis cassée à l'id 2 après modification. |
| `test_loki_routes.py` | 8 tests (TestClient, principal admin injecté, `app.state.loki` remplacé par un `httpx.MockTransport`) : Loki en 500 sur `stats`, `services` et `trace` > 502 `LOG_BACKEND_ERROR` au format commun ; Loki injoignable sur `stats` et `services` > 502 ; statistiques triées erreurs en tête ; liste des services ; vue par trace en 200 avec `jaeger_url` tiré de `JAEGER_URL`. |

## 4. Fonctionnement technique et fonctionnel

- `_chain()` reconstruit une chaîne comme le ferait `consumer.append()`, sans base.
- La falsification passe `http_code` de 403 à 200 sur la deuxième ligne : `verify()` renvoie
  `{"valid": False, "checked": 1, "broken_at_id": 2}`.

## 5. Flux de données et interactions

`LogFilter` > `logql.build` > chaîne LogQL comparée ; enregistrements de log > `from_log_record` > `entry_hash` > `verify`.

## 6. Démarrage et exécution

```bash
cd services/logs-service
pip install -e ../../libs/python/watchstore_common aiokafka pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q     # 15 passed
```

| Variable | Rôle | Défaut |
|---|---|---|
| `JWT_PUBLIC_KEY_PATH` | Valeur factice, comme dans `make test` et la CI | `/dev/null` |

## 7. Exemples pratiques

```bash
pytest -q -k filtres_refuses  # les 4 cas paramétrés, dont la tentative d'injection LogQL
pytest -q -k chaine           # falsification de l'audit détectée
```

## 8. Guide de navigation et de maintenance

- Tout nouveau filtre de `app/services/logql.py` doit avoir un cas accepté et un cas refusé ici.
- Tout nouveau motif de `app/security/masking.py` doit avoir une assertion dans `test_masquage`.
- Les routes `/v1/logs/*` sont testées avec un Loki simulé ; `/v1/audit*` (base réelle) et le consommateur Kafka ne le
  sont pas : utiliser la pile lancée et `tests/e2e`.

---
Liens : [README parent (services/logs-service)](../README.md)
