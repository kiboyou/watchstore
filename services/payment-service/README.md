# Service payments (Python / FastAPI)

Paiement simulé par défaut (refus au-dessus de PAYMENT_LIMIT_CENTS ou avec une carte finissant par 0000), ou
Stripe en **mode test** quand `STRIPE_SECRET_KEY` est défini et que la boutique fournit un payment method `pm_...`.

| | |
|---|---|
| Contrat | `contracts/openapi/payments.v1.yaml` |
| Données | PostgreSQL, schéma `payments` (rôle dédié `svc_payments`, DDL `data/databases/postgres/sql/03_payments.sql`) |
| Modèles | `app/schemas/contract_models.py`, généré depuis le contrat (ne pas modifier, la CI le compare) |
| Transverse | `libs/python/watchstore_common` (sécurité, logs, télémétrie, résilience, outbox) |
| Image | `services/<service>/Dockerfile`, `watchstore/payments:dev` |

```bash
pip install -e ../../libs/python/watchstore_common pytest pytest-asyncio
JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
```

---

## 1. Présentation et rôle

Payments est le service **Paiement**. Il a deux prestataires (colonne et champ `provider`) :

- `simulation` (par défaut, aucun appel externe) : règle déterministe `decide` : carte de test `0000` →
  `CARD_DECLINED_TEST`, montant > `PAYMENT_LIMIT_CENTS` → `AMOUNT_OVER_LIMIT`, sinon `captured` ;
- `stripe` (mode test) : utilisé seulement si `STRIPE_SECRET_KEY` (`sk_test_...`) est défini **et** que le corps
  contient `stripe_payment_method` (`pm_...`, créé dans le navigateur par la boutique `ui/storefront/`). Le service crée
  et confirme un PaymentIntent côté serveur avec la **même** `Idempotency-Key` (Stripe ne débite jamais deux fois).

Dans les deux cas il :

- encaisse une commande (`POST /v1/payments`) appelé par la Saga d'Orders, de façon **idempotente** (une
  `Idempotency-Key` = un seul paiement) ;
- enregistre le client payeur (`customer_id`) et l'**empreinte de la carte** (`card_fingerprint` : SHA-256 calculé
  par la boutique, ou empreinte Stripe), jamais le numéro ;
- expose la lecture d'un paiement et des paiements d'une commande (utilisés par la réconciliation d'Orders) ;
- écrit `payment_captured` ou `payment_refused` dans `payments.outbox`, publiés dans
  `watchstore.payments.v1` : c'est la source des KPI temps réel (chiffre d'affaires, commandes payées, refus) et de
  la **détection de fraude par client** (`FraudDetectionJob`).

Les refus provoquent côté Orders la **compensation** de la Saga (libération du stock).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  O["orders (svc-orders)<br/>Saga + réconciliation"] -->|"POST /v1/payments<br/>GET /v1/payments?order_id= (direct :8000)"| P["payments<br/>(FastAPI)"]
  ADM["admin"] -->|"via Traefik :8080<br/>/v1/payments"| P
  P -->|"SQL asyncpg"| PG[("PostgreSQL<br/>schéma payments + outbox")]
  PG -->|"WAL, Debezium"| K[["Kafka<br/>watchstore.payments.v1"]]
  K --> F["Spark Streaming : kpi_realtime,<br/>payment_failure_spike, order_peak,<br/>fraud_detection"]
  P -.->|"HTTPS (si STRIPE_SECRET_KEY)<br/>POST /v1/payment_intents"| S["Stripe (mode test)"]
  K --> L["Lake PySpark"]
  P -.->|"logs, /metrics, OTLP"| OBS["Fluent Bit, Prometheus, OTel"]
```

| Sens | Qui / quoi | Protocole | Détail |
|---|---|---|---|
| Entrant | orders (`svc-orders`, scope `payments:charge`) | HTTP direct `http://payments:8000` | encaissement, lecture |
| Entrant | `admin` | HTTP via Traefik (`PathPrefix(/v1/payments)`, `api-chain`) | lecture et encaissement manuel |
| Sortant | PostgreSQL | SQL (pool 1 à 5) | schéma `payments` |
| Sortant (indirect) | Kafka | CDC Debezium | `watchstore.payments.v1`, clé = `order_id` |
| Sortant (facultatif) | Stripe `https://api.stripe.com/v1` | HTTPS, client `httpx` (timeout 8 s, connexion 3 s), authentification par la clé secrète | `POST /payment_intents` (`confirm=true`, `expand[]=latest_charge`) |

Payments n'appelle aucun autre service WatchStore. Sans `STRIPE_SECRET_KEY`, il n'a aucune sortie Internet.

## 3. Structure détaillée

```
services/payment-service/
├── README.md
├── compose.yaml          conteneur payments
├── pyproject.toml        métadonnées Python, extras dev, réglages pytest
├── requirements.txt      dépendances d'exécution (uvicorn)
├── app/
│   ├── __init__.py
│   ├── main.py             POINT D'ENTRÉE : app FastAPI, lifespan (pool, client Stripe), router
│   ├── routers/            endpoints /v1/payments (controller)
│   ├── schemas/            contract_models.py GÉNÉRÉ depuis contracts/openapi/payments.v1.yaml (dto)
│   ├── services/           encaissement idempotent, lectures, règles decide() et stripe_outcome()
│   ├── clients/            appel HTTP à Stripe
│   ├── repositories/       SQL de la table payments + outbox
│   └── core/               Settings, pool PostgreSQL
└── tests/
    ├── test_charge_api.py  POST /v1/payments : validation (422), même clé en concurrence
    ├── test_read_api.py    routes de lecture et contrôle d'accès
    └── test_rules.py       règles decide() et stripe_outcome()
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : image `watchstore/payments:dev`, variables (dont `PAYMENT_LIMIT_CENTS` et `STRIPE_SECRET_KEY`, vide = simulation), clé publique JWT, labels Traefik et Prometheus, logs Fluent Bit. |
| `pyproject.toml`, `requirements.txt` | **Config** Python (voir orders, même modèle). |
| `app/main.py` | **Point d'entrée** : application, lifespan, inclusion du router. Voir [app/README.md](app/README.md). |
| `app/routers/payments.py` | `charge`, `payments_of_order`, `get_payment` : routes et rôles, sans logique. |
| `app/services/` | `payment_service.py` (`validate_charge`, `charge`, lectures), `payment_rules.py` (`decide`, `stripe_outcome`). |
| `app/clients/stripe_client.py` | `create_stripe_client`, `charge_stripe`. |
| `app/repositories/payment_repository.py` | Requêtes SQL, `PAYMENT_COLS`, outbox. |
| `app/core/` | `Settings` (instance `settings`) et pool asyncpg. |
| `app/schemas/contract_models.py` | **Généré** : `ChargeRequest` (importé par `services/payment_service.py` pour valider le corps de `POST`), `Payment`, `Provider`, `Method`, `Status`, `Error`. |
| `tests/` | Voir [tests/README.md](tests/README.md). |

Dossiers non créés : `models/` (la table `payments` est décrite en SQL dans `data/databases/postgres/sql/`, le service manipule des lignes asyncpg), `security/` (JWT et rôles vérifiés par `watchstore_common.security`), `exceptions/` (seul le format commun `ApiError` de `watchstore_common.errors` est utilisé).

## 4. Fonctionnement technique et fonctionnel

| Route | Rôles (scope) | Comportement |
|---|---|---|
| `POST /v1/payments` | `admin`, `service_account` (`payments:charge`) | En-tête `Idempotency-Key` obligatoire ; corps `{order_id, amount_cents, method, currency?, card_last4?, customer_id?, card_fingerprint?, stripe_payment_method?}` (Orders y recopie `customer_id` et le bloc `payment` de la commande), validé contre `ChargeRequest` du contrat : champ manquant ou invalide → **422** `VALIDATION_FAILED` au format `{code, message, trace_id}`, rien n'est enregistré. Nouveau : **201** `captured` ou **402** `refused` + `refusal_reason`, avec `provider`. Clé déjà vue, y compris par une requête simultanée : paiement existant, **200** (capturé) ou **402** (refusé). Stripe injoignable : **503** `PAYMENT_PROVIDER_UNAVAILABLE` (`Retry-After: 5`), rien n'est enregistré. |
| `GET /v1/payments?order_id=` | idem | `{"items": [...]}` triés par `created_at` (réconciliation d'Orders). |
| `GET /v1/payments/{payment_id}` | idem | Paiement ; 404 `NOT_FOUND` ; 422 si l'identifiant n'est pas un UUID. |

La lecture exige le même scope que l'encaissement : `svc-orders` n'a que `payments:charge`
(`docs/security/rbac_matrix.md`).

Règles :

- **Choix du prestataire** : `stripe` si le client Stripe existe (`STRIPE_SECRET_KEY` non vide au démarrage) **et**
  si `stripe_payment_method` est présent ; sinon `simulation` (y compris pour une commande de la console ou du
  générateur de trafic, qui n'envoient pas de `pm_...`).
- **Décision simulée** (`decide`, fonction pure) : la carte `0000` est testée **avant** le montant ; seuil
  `PAYMENT_LIMIT_CENTS` = 500 000 centimes (5 000 €) par défaut (`.env.example`).
- **Décision Stripe** (`stripe_outcome`, fonction pure) : HTTP ≥ 400 → `decline_code` ou `code` en majuscules
  (ex. `INSUFFICIENT_FUNDS`, `CARD_DECLINED`, à défaut `STRIPE_ERROR`) ; `succeeded` → accepté ; `requires_action`
  (3-D Secure, impossible à authentifier côté serveur) → `AUTHENTICATION_REQUIRED` ; autre statut → statut en
  majuscules. L'id du PaymentIntent va dans `provider_ref`, l'empreinte Stripe (`latest_charge...card.fingerprint`)
  remplace celle envoyée par la boutique.
- **Idempotence** : `payments.idem_key` UNIQUE ; Orders envoie `pay-<order_id>` : jamais deux
  encaissements pour une commande, même avec les retries du client résilient. L'insertion utilise
  `ON CONFLICT (idem_key) DO NOTHING` : une requête concurrente avec la même clé reçoit le paiement déjà enregistré.
- **Confidentialité** : `PAYMENT_COLS` exclut `idem_key`, `card_last4`, `customer_id`, `card_fingerprint` et
  `provider_ref` de toutes les réponses ; seuls les 4 derniers chiffres sont stockés (`card_last4 char(4)`), jamais
  le numéro complet.
- **Atomicité** : insertion du paiement et de l'événement outbox dans la même transaction (l'appel Stripe a lieu
  **avant**, hors transaction).

Données (schéma `payments`) : `payments` (`status` enum `authorized`, `captured`, `refused`, `refunded` ;
seuls `captured` et `refused` sont produits ; `method` ∈ `card`, `paypal`, `transfer` ; contrainte
`refused ⇒ refusal_reason non nul` ; colonnes `customer_id`, `card_fingerprint`, `provider` (défaut `simulation`),
`provider_ref`, index `idx_payments_customer`), `outbox` (`aggregate_id` = `order_id`).

Événements (`watchstore.payments.v1`) : `payment_captured`, `payment_refused`, payload
`{order_id, amount_cents, reason, customer_id, card_fingerprint, method, provider}` (`reason` nul si capturé).
`FraudDetectionJob` regroupe ces événements par `customer_id` (refus répétés, cartes multiples, rafale, montant
anormal).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant O as Orders (Saga)
  participant P as Payments
  participant S as Stripe (mode test)
  participant DB as PostgreSQL payments
  participant K as Kafka / Spark
  O->>P: POST /v1/payments (Idempotency-Key pay-ORDER_ID)
  P->>DB: SELECT ... WHERE idem_key
  alt déjà vu
    P-->>O: 200 (captured) ou 402 (refused), même paiement
  else nouveau
    alt Stripe configuré et stripe_payment_method présent
      P->>S: POST /payment_intents (Idempotency-Key identique)
      S-->>P: PaymentIntent ou erreur -> stripe_outcome
    else simulation
      P->>P: decide(amount_cents, card_last4)
    end
    P->>DB: TX : INSERT payments ON CONFLICT DO NOTHING + outbox payment_captured | payment_refused
    P-->>O: 201 captured | 402 refused + refusal_reason (+ provider)
  end
  O->>O: confirm (201) ou release + payment_failed (402)
  DB-->>K: Debezium -> watchstore.payments.v1 -> KPI 1 min, pic de refus, pic de commandes, fraude par client
```

## 6. Démarrage et exécution

Prérequis : `make init`, PostgreSQL initialisé (`svc_payments`, `03_payments.sql`). Aucun autre service requis.

```bash
make up
make restart s=payments
make logs s=payments
cd services/payment-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
make test                       # depuis la racine (payments inclus)
```

| Variable (conteneur) | Rôle | Défaut / source |
|---|---|---|
| `SERVICE_NAME` | nom dans logs et traces | `payments` |
| `LOG_LEVEL`, `TZ` | niveau de log, fuseau | `INFO`, `Europe/Paris` |
| `DATABASE_URL` | connexion PostgreSQL | `postgresql://svc_payments:${PAYMENTS_DB_PWD}@postgres:5432/${POSTGRES_DB}` |
| `JWT_PUBLIC_KEY_PATH` | clé publique RS256 | `/run/secrets/jwt_public.pem` |
| `OTLP_ENDPOINT` | traces | `otel-collector:4317` |
| `AUTH_URL` | posée par le compose (non utilisée par le code) | `http://auth:8000` |
| `PAYMENT_LIMIT_CENTS` | seuil de refus `AMOUNT_OVER_LIMIT` | `500000` (`.env.example` ; défaut du code identique) |
| `STRIPE_SECRET_KEY` | clé secrète Stripe **de test** (`sk_test_...`) ; vide = simulation seule | vide (`.env.example`, `${STRIPE_SECRET_KEY:-}` dans le compose) |

`STRIPE_PUBLISHABLE_KEY` (`.env.example`) n'est pas lu par payments : c'est la clé publique utilisée côté boutique.

## 7. Exemples pratiques

```bash
# Jeton admin (mot de passe = DEMO_PASSWORD du .env)
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@watchstore.local","password":"<DEMO_PASSWORD>"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -s "http://localhost:8080/v1/payments?order_id=<order_id>" -H "Authorization: Bearer $TOKEN"
# {"items":[{"payment_id":"...","order_id":"...","amount_cents":129000,"currency":"EUR","method":"card",
#            "status":"captured","refusal_reason":null,"provider":"simulation","created_at":"..."}]}
```

| Entrée | Résultat |
|---|---|
| `card_last4: "0000"`, 1 290 € | 402, `CARD_DECLINED_TEST` (`make demo-refus`) |
| `card_last4: "4242"`, 6 000 € | 402, `AMOUNT_OVER_LIMIT` |
| `card_last4: "4242"`, 249 € | 201, `captured` |
| même `Idempotency-Key` rejouée | même paiement, 200 ou 402 |
| `stripe_payment_method: "pm_card_visa"` (Stripe configuré) | 201, `provider: "stripe"` |
| `stripe_payment_method: "pm_card_chargeDeclinedInsufficientFunds"` | 402, `INSUFFICIENT_FUNDS` |

```sql
SELECT provider, status, refusal_reason, count(*) FROM payments.payments GROUP BY 1, 2, 3;
SELECT customer_id, count(DISTINCT card_fingerprint) FROM payments.payments
 WHERE created_at > now() - interval '10 minutes' GROUP BY 1;     -- ce que compte fraud_multiple_cards
SELECT event_type, payload->'payload' FROM payments.outbox ORDER BY created_at DESC LIMIT 5;
```

| Pour... | Ouvrir |
|---|---|
| changer la règle de refus | `app/services/payment_rules.py`, `decide` (+ `tests/test_rules.py`) |
| changer l'interprétation d'une réponse Stripe | `app/services/payment_rules.py`, `stripe_outcome` (+ `tests/test_rules.py`) |
| activer Stripe | `STRIPE_SECRET_KEY=sk_test_...` dans `.env` puis `make restart s=payments` |
| changer le seuil | `PAYMENT_LIMIT_CENTS` dans `.env` puis `make restart s=payments` |
| ajouter une colonne exposée | `PAYMENT_COLS` + contrat |

## 8. Guide de navigation et de maintenance

- Nouvelle route : contrat `contracts/openapi/payments.v1.yaml` → modèles régénérés → `app/routers/payments.py`, logique dans `app/services/`, SQL dans `app/repositories/`.
- Ne jamais exposer `card_last4` ni `idem_key` (les tests de `test_read_api.py` le vérifient).
- Un remboursement (`refunded`) n'est pas implémenté : les annulations après paiement sont signalées
  `refund_required` par Orders et traitées à la main.
- Logs : `make logs s=payments` ; Loki `{service="payments"}` ; métriques `http_requests_total{status="402"}`.
- Le corps de `POST` est validé par `validate_charge` (modèle `ChargeRequest` généré du contrat) : modifier un champ
  d'entrée = contrat d'abord, puis régénérer `contract_models.py`.
- Pièges : une clé `sk_live_` n'est pas refusée par le code : n'utiliser que des clés de test. Avec Stripe, une carte exigeant 3-D Secure est toujours refusée
  (`AUTHENTICATION_REQUIRED`).
- Logs Stripe : une erreur réseau donne `PAYMENT_PROVIDER_UNAVAILABLE` (503) ; la Saga d'Orders la traite comme
  `payment_unavailable` (compensation).

---

Liens : [README racine](../../README.md) · [services/](../README.md) · [app/](app/README.md) · [tests/](tests/README.md) ·
[Saga côté Orders](../orders-service/README.md)
