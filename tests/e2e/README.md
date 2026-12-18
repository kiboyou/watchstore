# tests/e2e/ : parcours de bout en bout sur la pile lancée

## 1. Présentation et rôle

`test_parcours.py` vérifie, sur la pile réellement démarrée, les comportements que le sujet demande de **prouver** :
authentification (401), autorisation par rôle (403), lecture autorisée (200), Saga complète payée (201), compensation
après refus de paiement avec stock rendu (402), idempotence de la création de commande. C'est aussi la preuve
affichée par `make test-e2e` dans le tableau « Démonstrations de soutenance » du README racine.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  P["pytest + httpx<br/>test_parcours.py"] -->|"POST /v1/auth/login, /v1/auth/token"| T["Traefik :8080"]
  P -->|"GET/POST /v1/orders, POST /v1/customers"| T
  P -->|"GET /v1/inventory/WS-000002"| T
  T -.->|"ForwardAuth /v1/auth/verify"| A["auth"]
  T --> O["orders"]
  T --> I["inventory"]
  O -->|"GraphQL productsByIds"| C["catalog"]
  O -->|"réservation, confirm/release"| I
  O -->|"paiement"| PAY["payments"]
```

| Sens | Avec | Protocole |
|---|---|---|
| Entrant | `make test-e2e` (machine), job CI `e2e` | pytest |
| Sortant | Traefik (`GATEWAY_URL`) | HTTP/JSON, JWT Bearer |

Données attendues : comptes `admin@`, `analyst@watchstore.local` (seed-auth), compte technique `svc-web`, produit
`WS-000002` (Seiko 5 Sports, 299 €, catalogue d'exemple) avec du stock à Reims et Paris
(`data/databases/postgres/sql/07_seed_reference.sql`).

## 3. Structure détaillée

```
tests/e2e/
├── README.md
└── test_parcours.py
```

| Élément de `test_parcours.py` | Rôle |
|---|---|
| `GW`, `PWD` | `GATEWAY_URL` (défaut `http://localhost:8080`), `DEMO_PASSWORD` (défaut factice si absent) |
| `login(role)` | `POST /v1/auth/login` avec `<role>@watchstore.local` ; renvoie l'en-tête `Authorization` |
| `service_token()` | `POST /v1/auth/token` avec `svc-web` / `SVC_WEB_API_KEY` |
| fixture `customer` (module) | Crée un client `e2e-xxxxxx@example.com` par `POST /v1/customers` (compte `svc-web`) |
| `_order(customer, last4, key)` | `POST /v1/orders` 1 × `WS-000002`, carte `last4`, `Idempotency-Key = key` |
| `test_sans_jeton_401` | `GET /v1/orders` sans jeton → **401** (ForwardAuth) |
| `test_jeton_invalide_401` | jeton `abc.def.ghi` → **401** |
| `test_analyst_ne_cree_pas_de_commande_403` | `analyst` sur `POST /v1/orders` → **403** (`require_role("admin", "service_account")`) |
| `test_analyst_lit_les_commandes_200` | `analyst` sur `GET /v1/orders` → **200** |
| `test_commande_payee_201` | carte `4242` → **201**, `status = paid` |
| `test_paiement_refuse_stock_rendu_402` | carte `0000` → **402**, `status = payment_failed`, quantités de `WS-000002` (`on_hand`, `reserved`, `available` par entrepôt) identiques avant/après ; `version` est exclu car la réservation puis la libération l'incrémentent |
| `test_idempotence_meme_cle_meme_commande` | deux envois avec la même clé → **201** deux fois, `Idempotent-Replayed: true`, même `order_id` |

## 4. Fonctionnement technique et fonctionnel

- **Sécurité en profondeur** : les 401 viennent de Traefik (ForwardAuth vers `auth`), le 403 du service Orders qui
  revérifie le JWT et contrôle le rôle.
- **Saga** : le paiement refusé par la règle `CARD_DECLINED_TEST` (carte finissant par `0000`,
  `services/payment-service/app/main.py`) déclenche la compensation `POST /v1/reservations/{id}/release` ; le test compare
  le JSON complet de `GET /v1/inventory/WS-000002` avant et après.
- **Idempotence** : Orders stocke l'empreinte du corps dans `orders.idempotency_keys` ; le rejeu renvoie le code et
  le corps d'origine avec `Idempotent-Replayed: true`.
- Chaque test de commande génère une clé unique (`uuid4`) : les tests sont rejouables sans nettoyage.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant P as pytest
  participant T as Traefik
  participant O as orders
  participant I as inventory
  participant PAY as payments
  P->>T: GET /v1/inventory/WS-000002 (admin)
  T-->>P: stock avant
  P->>T: POST /v1/orders carte 0000
  T->>O: Saga
  O->>I: réserve
  O->>PAY: paie
  PAY-->>O: 402 CARD_DECLINED_TEST
  O->>I: release (compensation)
  O-->>P: 402 payment_failed
  P->>T: GET /v1/inventory/WS-000002 (admin)
  T-->>P: stock après == stock avant
```

Effets de bord : un client `e2e-…@example.com` par exécution et trois commandes (une payée, une refusée, une
idempotente) qui partent ensuite dans l'outbox, Kafka et les KPI si le profil `stream` tourne.

## 6. Démarrage et exécution

Prérequis : `make up` terminé (services sains, `seed-auth` et `seed-catalog` passés), Python avec `pytest` et `httpx`.

| Variable | Rôle | Défaut |
|---|---|---|
| `GATEWAY_URL` | Adresse de la gateway | `http://localhost:8080` |
| `DEMO_PASSWORD` | Mot de passe des comptes de démonstration | passé par `make test-e2e` depuis `.env` (défaut du code : `changeme-12-caracteres`) |
| `SVC_WEB_API_KEY` | Clé du compte `svc-web` | passée par `make test-e2e` depuis `.env` (défaut du code : `changeme`) |

```bash
make test-e2e
# ou à la main :
set -a; source .env; set +a; pytest -q tests/e2e
GATEWAY_URL=http://localhost:8090 make test-e2e    # si GATEWAY_PORT a été changé
```

En CI (job `e2e`, push sur `main` et `develop`) : `HOST_UID=$(id -u) make up`, `pip install pytest httpx`, 60 s
d'attente, `make test-e2e`, puis `docker compose logs --tail=200` dans tous les cas.

## 7. Exemples pratiques

```text
$ make test-e2e
.......                                                                  [100%]
7 passed
```

Rejouer un cas à la main :

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080/v1/orders        # 401
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d "{\"email\":\"analyst@watchstore.local\",\"password\":\"$DEMO_PASSWORD\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $TOKEN" http://localhost:8080/v1/orders   # 200
```

## 8. Guide de navigation et de maintenance

- **Nouveau cas** : fonction `test_*` ; réutiliser `login(role)`, `service_token()` et `_order(...)`.
- **Produit de test** : `WS-000002` est en dur ; s'il change dans `data/databases/mongo/seed/02_exemples_produits.json` ou s'il
  n'a plus de stock, `test_commande_payee_201` échoue en 409.
- **`401` partout** : `DEMO_PASSWORD` du shell différent de celui du `.env` lu par `seed-auth`, ou `make up` pas fini.
- **`409 INSUFFICIENT_STOCK`** : stock de `WS-000002` épuisé (par exemple après `make demo`) : réapprovisionner
  (`PUT /v1/inventory/WS-000002`, voir `docs/FLUX.md`, section 15).
- **`503`** : une dépendance de la Saga n'est pas prête (disjoncteur ouvert) ; attendre ou `make logs s=orders`.
- Le client de test utilise le domaine réservé `example.com` (RFC 2606), comme le générateur de trafic
  (`example.com/.org/.net`) : aucun e-mail ne peut partir vers un domaine réel.

---
Liens : [README parent](../README.md)
