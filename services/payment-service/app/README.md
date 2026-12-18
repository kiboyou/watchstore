# services/payment-service/app : code du service Paiement

## 1. Présentation et rôle

Paquet Python `app` du service payments, copié dans l'image et servi par `uvicorn app.main:app` (port
8000). Il contient la règle de décision simulée, l'appel à Stripe en mode test (facultatif),
l'encaissement idempotent et les lectures. Interlocuteurs : PostgreSQL (schéma `payments`) et, seulement si
`STRIPE_SECRET_KEY` est défini, l'API Stripe (`https://api.stripe.com/v1`).
Le code est rangé selon le découpage du cours : un dossier par couche, chaque dossier est un paquet Python.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  O["orders (Saga, réconciliation)"] -->|HTTP| RT["routers/payments.py"]
  MAIN["main.py<br/>app + lifespan"] --> RT
  RT --> SV["services/payment_service.py"]
  SV --> DEC["services/payment_rules.py<br/>decide(), stripe_outcome()"]
  SV --> CS["clients/stripe_client.py<br/>charge_stripe()"] -->|"HTTPS httpx<br/>POST /payment_intents"| ST["Stripe (mode test)"]
  CS --> DEC
  SV --> RP["repositories/payment_repository.py"]
  RP -->|"SQL asyncpg"| PG[("payments.payments<br/>+ outbox")]
  CM["schemas/contract_models.py (généré)"] -.-> SV
  LIB["watchstore_common<br/>app_factory, security, events, errors"] -.-> MAIN & RT & SV & RP
  PG -->|Debezium| K[["watchstore.payments.v1"]]
```

## 3. Structure détaillée

```
app/
├── __init__.py                 paquet (docstring seule)
├── main.py                     POINT D'ENTRÉE : create_app, lifespan, include_router
├── routers/
│   └── payments.py             POST /v1/payments, GET /v1/payments?order_id=, GET /v1/payments/{id}
├── schemas/
│   └── contract_models.py      GÉNÉRÉ, ne pas modifier
├── services/
│   ├── payment_service.py      validate_charge, charge, payments_of_order, get_payment
│   └── payment_rules.py        decide, stripe_outcome, _fingerprint (règles pures)
├── clients/
│   └── stripe_client.py        create_stripe_client, charge_stripe
├── repositories/
│   └── payment_repository.py   PAYMENT_COLS, SQL de payments, outbox
└── core/
    ├── config.py               Settings et instance settings
    └── database.py             pool asyncpg
```

Équivalence avec un projet Spring Boot :

| Python (ici) | Spring Boot |
|---|---|
| `routers/` | `controller` |
| `schemas/` | `dto` |
| `services/` | `service` |
| `clients/` | `client` |
| `repositories/` | `repository` |
| `core/` | `config` |

Dossiers non créés : `models/` (la table `payments` est décrite en SQL dans `data/databases/postgres/sql/`,
lignes asyncpg manipulées telles quelles), `security/` (JWT et rôles vérifiés par `watchstore_common.security`),
`exceptions/` (seul `ApiError` de `watchstore_common.errors` est utilisé).

| Dossier / fichier | Rôle |
|---|---|
| `main.py` | **Point d'entrée** : `create_app`, `lifespan` (pool 1 à 5 + client `httpx` Stripe si clé), inclusion du router. |
| `routers/payments.py` | Routes et contrôle des rôles (scope `payments:charge`). Aucune logique : applique le code HTTP choisi par le service. |
| `schemas/contract_models.py` | **Généré** depuis `contracts/openapi/payments.v1.yaml` (`ChargeRequest`, `Payment`, `Provider`, `Method`, `Status`, `Error`) ; comparé par la CI. `services/payment_service.py` importe `ChargeRequest`. |
| `services/` | Encaissement, lectures et règles pures (voir section 4). |
| `clients/stripe_client.py` | `STRIPE_API`, `create_stripe_client`, `charge_stripe`. |
| `repositories/payment_repository.py` | `PAYMENT_COLS`, `find_by_key`, `insert_payment`, `write_event`, `by_order`, `by_id`. |
| `core/config.py` | `Settings` (`payment_limit_cents`, `stripe_secret_key`) et l'instance `settings`. `core/database.py` : `create_pool`. |

## 4. Fonctionnement technique et fonctionnel

| Élément | Responsabilité |
|---|---|
| `decide(amount_cents, card_last4)` | `"CARD_DECLINED_TEST"` si carte `0000`, sinon `"AMOUNT_OVER_LIMIT"` si montant > seuil, sinon `None`. |
| `stripe_outcome(status_code, body)` | Réponse Stripe → `(raison ou None, id du PaymentIntent, empreinte)` : erreur → `decline_code`/`code` en majuscules ; `succeeded` → accepté ; `requires_action` → `AUTHENTICATION_REQUIRED`. |
| `_fingerprint(pi)` | Empreinte `latest_charge.payment_method_details.card.fingerprint` (None si la charge n'est pas développée). |
| `charge_stripe(stripe, body, idempotency_key)` | `POST /payment_intents` (montant, devise en minuscules, `payment_method`, `confirm=true`, paiements sans redirection, `metadata[order_id]`, `expand[]=latest_charge`) avec la même `Idempotency-Key` ; erreur réseau → `ApiError 503 PAYMENT_PROVIDER_UNAVAILABLE`. |
| `validate_charge(body)` | Corps validé contre `ChargeRequest` (contrat) : champ manquant ou invalide → `ApiError 422 VALIDATION_FAILED` (« Champ order_id manquant »), avant tout accès à la base ou à Stripe. |
| `charge(pool, stripe, body, idempotency_key)` | `validate_charge` ; rejeu par `idem_key` (200 ou 402) ; choix du prestataire (`stripe` si client Stripe et `stripe_payment_method`, sinon `simulation`) ; transaction `INSERT payments ... ON CONFLICT (idem_key) DO NOTHING` (si conflit : renvoie le paiement existant) + `write_outbox(payment_captured | payment_refused)` avec `customer_id`, `card_fingerprint`, `method`, `provider` ; renvoie (201 ou 402, corps). |
| `payments_of_order` | Paiements d'une commande (`order_id` UUID obligatoire). |
| `get_payment` | Un paiement ou 404 `NOT_FOUND`. |
| `PAYMENT_COLS` | Liste blanche des colonnes renvoyées (dont `provider` ; ni `idem_key`, ni `card_last4`, ni `customer_id`, `card_fingerprint`, `provider_ref`). |

## 5. Flux de données et interactions

JSON de la Saga → `routers/payments.charge` → `services/payment_service.charge` → `decide` (simulation) ou `charge_stripe` + `stripe_outcome` (Stripe) → transaction
(`payments`, `outbox`) → réponse `{payment_id, order_id, status, refusal_reason, provider}`. L'outbox part dans Kafka
via Debezium (enveloppe `source="payments-service"`, clé `order_id`) et alimente les KPI de Spark Structured Streaming et la détection de
fraude par client (`FraudDetectionJob`, qui lit `customer_id`, `card_fingerprint` et `amount_cents`).

## 6. Démarrage et exécution

Lancé par `make up` / `make restart s=payments`. Hors Docker :
`cd services/payment-service && DATABASE_URL=... JWT_PUBLIC_KEY_PATH=... PAYMENT_LIMIT_CENTS=500000 uvicorn app.main:app --port 8000`
(ajouter `STRIPE_SECRET_KEY=sk_test_...` pour activer Stripe).
Variables : voir [../README.md](../README.md), section 6.

## 7. Exemples pratiques

```python
from app.services.payment_rules import decide
decide(1000, "0000")      # 'CARD_DECLINED_TEST'
decide(10**9, "4242")     # 'AMOUNT_OVER_LIMIT'
decide(24900, "4242")     # None -> captured

from app.services.payment_rules import stripe_outcome
stripe_outcome(200, {"id": "pi_3", "status": "requires_action"})   # ('AUTHENTICATION_REQUIRED', 'pi_3', None)
```

| Pour... | Modifier |
|---|---|
| ajouter une carte de test | `services/payment_rules.decide` + `tests/test_rules.py` |
| exposer un nouveau champ | `repositories/payment_repository.PAYMENT_COLS` + contrat |
| traiter un nouveau statut Stripe | `services/payment_rules.stripe_outcome` + `tests/test_rules.py` |
| ajouter un champ à l'événement (lu par le temps réel) | `write_event` dans `services/payment_service.charge` + `data/spark-streaming/jobs` |

## 8. Guide de navigation et de maintenance

- `decide` et `stripe_outcome` restent des fonctions pures : les tester sans base ni réseau.
- L'appel Stripe est hors transaction : ne pas le déplacer dans la transaction (connexion tenue pendant l'appel).
- Toute écriture passe par une transaction qui écrit aussi l'outbox.
- Nouvelle route : contrat → régénérer `schemas/contract_models.py` → `routers/` → `services/` → `repositories/`.
- Ne pas éditer `schemas/contract_models.py` (régénérer avec `make gen`).
- Logs : `make logs s=payments`.

---

Liens : [README parent (services/payment-service)](../README.md) · [tests](../tests/README.md)
