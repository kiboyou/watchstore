# tools/traffic-generator/ : trafic de démonstration et preuve d'exactly-once

## 1. Présentation et rôle

Ce dossier simule le **site marchand** : des visiteurs regardent des montres, en mettent au panier, commandent ou
abandonnent. Tout passe par les vraies interfaces, de sorte que ce qui s'affiche ensuite (KPI, alertes, lake) provient
du parcours réel API → outbox → Debezium → Kafka → Spark Structured Streaming → `analytics` → Dashboard.

Il contient aussi `compare_counts.py`, qui prouve l'**exactly-once** après une panne du driver Spark Structured Streaming (ADR-009, ADR-021).

| Fichier | Fonction |
|---|---|
| `generate.py` | Sessions de navigation (Kafka `watchstore.clickstream.v1`) et commandes (`POST /v1/orders` via Traefik) |
| `customers.py` | 160 clients fictifs déterministes |
| `compare_counts.py` | Compare les `payment_captured` de Kafka et la somme `orders_count` calculée par Spark Structured Streaming |
| `latency_check.py` | Délais de bout en bout (`make latency-check`) : stock vers onglet Logistique, prix vers boutique ; résultats dans `tests/charge/` |
| `load_test.py` | Test de charge (`make load-test`) : latences p50/p95/p99, intégrité de la base sous charge, quotas, EXPLAIN ANALYZE ; résultats dans `tests/charge/` |
| `Dockerfile` | Image `watchstore/traffic-generator:dev` |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["make demo / demo-rupture / demo-refus / check-counts"] --> TG["conteneur traffic-generator<br/>(profil demo)"]
  TG -->|"POST /v1/auth/token (svc-web)"| T["Traefik :8080"]
  TG -->|"GraphQL products, POST /v1/customers, POST /v1/orders"| T
  T --> AUTH["auth"]
  T --> CAT["catalog"]
  T --> ORD["orders (Saga)"]
  TG -->|"product_view, add_to_cart, checkout_started"| K[["Kafka<br/>watchstore.clickstream.v1"]]
  TG -->|"SQL lecture (backup_ro)"| PG[("PostgreSQL<br/>orders.customers, analytics.kpi_windows")]
  K --> FL["Spark Streaming abandoned_cart"]
  ORD -->|"outbox, Debezium"| K2[["watchstore.payments.v1 ..."]]
  K2 --> CC["compare_counts.py"]
```

| Sens | Avec | Protocole | Détail |
|---|---|---|---|
| Entrant | `Makefile` | `docker compose run --rm` | profils `stream` et `demo` activés |
| Sortant | `traefik:8080` (`GATEWAY_URL`) | HTTP | jeton du compte technique `svc-web` (scope `orders:create`), GraphQL du catalogue, création de clients et de commandes |
| Sortant | `kafka:9092` (`KAFKA_BOOTSTRAP`) | Kafka | producteur idempotent vers `watchstore.clickstream.v1` ; consommateur `read_committed` de `watchstore.payments.v1` (comptage) |
| Sortant | `postgres:5432` (`ANALYTICS_DSN`) | SQL | rôle `backup_ro`, lecture seule de `orders.customers` et `analytics.kpi_windows` ; pour `load_test.py`, contrôles d'intégrité (`orders`, `inventory`) et `EXPLAIN ANALYZE` |

## 3. Structure détaillée

```
tools/traffic-generator/
├── README.md
├── Dockerfile
├── generate.py          point d'entrée par défaut (CMD de l'image)
├── customers.py         module importé par generate.py
├── compare_counts.py    point d'entrée de make check-counts
├── latency_check.py     point d'entrée de make latency-check
└── load_test.py         point d'entrée de make load-test
```

| Fichier | Rôle |
|---|---|
| `Dockerfile` | `python:${PYTHON_VERSION}-slim` (argument de build passé par `tools/compose.yaml`, `3.12` par défaut) + `httpx`, `confluent-kafka`, `asyncpg` ; copie les `*.py` ; `CMD ["python", "generate.py"]`. Contexte de build = ce dossier (`tools/compose.yaml`). |
| `generate.py` | Boucle infinie de sessions ; options `--rate`, `--burst`, `--declined`. |
| `load_test.py` | Paliers de clients simultanés (`--levels`, `--duration`) ; carte de test 0000 pour que la Saga rende le stock ; rapport Markdown sur la sortie standard. |
| `customers.py` | `customers(n=160)` : liste de dicts `{email, first_name, last_name, phone, country_code}`, graine fixe `2026`. |
| `compare_counts.py` | `kafka_count()` et `spark_count()`, affiche l'écart. |

Un `__pycache__/` peut apparaître localement : il est ignoré par git (`.gitignore`).

## 4. Fonctionnement technique et fonctionnel

**`generate.py`**

1. Obtient un jeton : `POST /v1/auth/token` `{client_id: "svc-web", api_key: SVC_WEB_API_KEY}` ; il le redemande sur
   un `401` (jeton expiré au bout de 15 min).
2. Lit le catalogue : GraphQL `products(filter: {status: ACTIVE}, first: 100)` ; poids de popularité
   `1 / sqrt(prix en euros)` (les montres les moins chères se vendent plus souvent) ; relu toutes les 10 min.
3. Prépare les clients (`customer_pool`) : ceux déjà présents sont retrouvés par e-mail dans `orders.customers`
   (lecture SQL), les autres créés par `POST /v1/customers`. Un client sur cinq est un « habitué ».
4. Pour chaque session (`--rate` sessions par seconde, 1 par défaut) :
   - 1 à 4 `product_view`, puis un `add_to_cart` (montre vue en dernier, ou la référence `--burst`) ;
   - commande dans 55 % des cas (toujours avec `--burst`), sinon panier abandonné (détecté par `AbandonedCartJob`) ;
   - une commande sur cinq ajoute un bracelet ; acheteur habitué 40 % du temps ;
   - paiement carte 78 % / PayPal 17 % / virement 5 % ; avec `--declined`, carte `0000` (refus systématique) ;
   - `checkout_started` puis `POST /v1/orders` avec `Idempotency-Key: gen-<session>` ; affiche le code HTTP et
     `order_ref` (ou le `code` d'erreur). Une erreur réseau est affichée sans arrêter la boucle.
5. Les événements de clic suivent l'enveloppe commune (`contracts/events/event_envelope.schema.json`, `source = web`,
   clé Kafka = `session_id`).

Règle métier induite : Payments refuse tout montant au-delà de `PAYMENT_LIMIT_CENTS` (5 000 €) ; l'Omega à 6 400 € du
catalogue d'exemple produit donc des refus « naturels ».

**`customers.py`** : prénoms et noms français courants, e-mails sur `example.com/.org/.net` (RFC 2606), téléphones
`+33 6 39 98 xx xx` (plage réservée à la fiction par l'ARCEP), pays FR 85 %, BE 7 %, CH 5 %, LU 3 %. Mêmes 160 personnes
à chaque lancement.

**`compare_counts.py`** : lit `watchstore.payments.v1` de bout en bout (groupe jetable `count-<pid>`, offsets non
validés, `read_committed`) et compte les `payment_captured` ; lit `SUM(value)` de `analytics.kpi_windows` où
`metric = 'orders_count'`. Écart attendu : 0.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  autonumber
  participant G as generate.py
  participant T as Traefik
  participant K as Kafka
  participant O as orders
  G->>T: POST /v1/auth/token (svc-web)
  G->>T: GraphQL products (catalogue)
  G->>T: POST /v1/customers (clients absents)
  loop chaque session
    G->>K: product_view x1..4, add_to_cart
    alt 55 % (ou --burst)
      G->>K: checkout_started
      G->>T: POST /v1/orders + Idempotency-Key gen-session
      T->>O: Saga (catalog, inventory, payments)
      O-->>G: 201 / 402 / 409 / 503
    else panier abandonné
      Note over K: AbandonedCartJob alerte après 30 min d'inactivité
    end
  end
```

## 6. Démarrage et exécution

Prérequis : `make up-stream` (le service dépend de `auth` et `orders` sains, et de `kafka`).

| Variable | Rôle | Défaut |
|---|---|---|
| `GATEWAY_URL` | Adresse de Traefik vue depuis le réseau Docker | `http://traefik:8080` (compose et code) |
| `SVC_WEB_API_KEY` | Clé du compte technique `svc-web` | `CHANGE_ME` dans `.env.example` (aléatoire après `make init`) |
| `ANALYTICS_DSN` | DSN PostgreSQL en lecture (`backup_ro`, mot de passe `BACKUP_DB_PWD`) | défini par `tools/compose.yaml` ; sans lui, `generate.py` recrée tous les clients |
| `KAFKA_BOOTSTRAP` | Adresse du broker Kafka (`generate.py` et `compare_counts.py`) | `kafka:9092` (`.env.example`, transmis par `tools/compose.yaml` ; même défaut dans le code) |
| `PYTHON_VERSION` (build) | Version de l'image de base `python:<version>-slim` | `3.12` (`.env.example`) |

| Commande | Effet |
|---|---|
| `make demo` | `python generate.py --rate 2` (Ctrl+C pour arrêter) |
| `make demo-rupture` | `--rate 3 --burst WS-000001` : rafale sur une série limitée, alerte `low_stock` |
| `make demo-refus` | `--rate 1 --declined` : paiements refusés, stock rendu par la Saga |
| `make check-counts` | `python compare_counts.py` |
| `docker compose --profile stream --profile demo up -d traffic-generator` | génération en arrière-plan (1 session/s) |

## 7. Exemples pratiques

```text
$ make demo
160 clients prêts
201 WS-2026-000412
201 WS-2026-000413
402 WS-2026-000414          # montant > 5 000 € ou carte refusée
409 INSUFFICIENT_STOCK      # référence épuisée : réapprovisionner (docs/FLUX.md, section 15)

$ make check-counts
Kafka (payment_captured) : 1287
Spark (orders_count)      : 1287
Écart                     : 0
```

Vérifier le clickstream produit :

```bash
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic watchstore.clickstream.v1 --max-messages 3
```

| Pour… | Ouvrir |
|---|---|
| Changer les proportions (commande, bracelet, moyens de paiement) | `generate.py`, fonction `main()` et `payment()` |
| Changer la clientèle | `customers.py` |
| Changer la preuve exactly-once | `compare_counts.py` |
| Changer les variables ou dépendances du conteneur | service `traffic-generator` de `tools/compose.yaml` |

## 8. Guide de navigation et de maintenance

- **Nouveau scénario** : option `argparse` dans `generate.py` puis cible dans le `Makefile` (activer `--profile stream --profile demo`).
- **Nouveau type de clic** : `click(session, "<event_type>", ...)` ; vérifier qu'un job de `data/spark-streaming` ou le lake le lit.
- Logs : sortie directe de `make demo` ; en arrière-plan `docker compose logs -f traffic-generator`.
- **`401` en boucle** : `SVC_WEB_API_KEY` du `.env` différente de celle enregistrée par `seed-auth` (relancer `make seed`).
- **`405` au démarrage** : la route `/v1/auth` n'est pas encore connue de Traefik ; le conteneur redémarre seul (`restart: on-failure`).
- **`409 INSUFFICIENT_STOCK`** : stock épuisé ; `PUT /v1/inventory/{product_id}` (voir `docs/FLUX.md`, section 15).
- **Écart non nul dans `check-counts`** : attendre que le trafic continue au moins 10 minutes (tolérance de retard de `KpiRealtimeJob`).

---
Liens : [README parent](../README.md) · [chaos/](../chaos/README.md)
