# contracts/events/ : enveloppe commune des événements Kafka

## 1. Présentation et rôle

Ce dossier fixe le **format de tout événement métier** publié dans Kafka (`watchstore.<domaine>.v1`) : une
enveloppe identique quel que soit le producteur, avec un `payload` libre propre à chaque type d'événement.
C'est le contrat entre les producteurs Python (outbox des services Orders, Inventory, Payments ; générateur de
clickstream) et les consommateurs PySpark (Spark Structured Streaming et lake).

Points clés : `event_id` sert à la **déduplication** (exactly-once, ADR-009) ; `event_time` est l'**heure métier**,
base des fenêtres et watermarks de Spark Structured Streaming.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  E["contracts/events/<br/>event_envelope.schema.json"]
  E -.-> P1["libs/python events.py<br/>envelope(), write_outbox()"]
  E -.-> P2["tools/traffic-generator<br/>generate.py click()"]
  P1 -->|"INSERT outbox.payload (jsonb)"| PG[("PostgreSQL<br/>orders/inventory/payments.outbox")]
  PG -->|"WAL + EventRouter<br/>(Debezium)"| K[["Kafka<br/>watchstore.*.v1"]]
  P2 -->|"produce direct"| K
  K --> FL["Spark Structured Streaming<br/>jobs/common.py<br/>(DLQ)"]
  K --> RAW["lake raw_ingest.py"] --> STG["lake staging.py<br/>from_json(ENVELOPE)"]
  E -.-> FL
  E -.-> STG
```

- **Producteurs** : `libs/python/watchstore_common/src/watchstore_common/events.py` (`envelope()`, `write_outbox()`),
  utilisé par orders, inventory, payments ; `tools/traffic-generator/generate.py` (fonction `click`, topic
  `watchstore.clickstream.v1`).
- **Consommateurs** : `data/spark-streaming/jobs/common.py` (constante `ENVELOPE`, fonctions `parse`, `valid`,
  `dead_letters`), `data/lakehouse/jobs/staging.py` (constante `ENVELOPE`), `tools/traffic-generator/compare_counts.py`
  (lit `event_type`).
- **Hors contrat** : les messages de `watchstore.catalog.v1` (change stream MongoDB, transformation
  `ExtractNewDocumentState`) ne suivent **pas** cette enveloppe (document à plat + `__op`, `__ts_ms`).

## 3. Structure détaillée

```
contracts/events/
├── README.md
└── event_envelope.schema.json
```

| Fichier | Rôle |
|---|---|
| `event_envelope.schema.json` | JSON Schema (draft 2020-12) de l'enveloppe. Fichier JSON : non modifiable par commentaire, décrit ci-dessous. Non généré. |

Champs (obligatoires : `event_id`, `event_type`, `event_time`, `source`, `schema_version`, `payload`) :

| Champ | Type JSON Schema | Obligatoire | Description / usage réel |
|---|---|---|---|
| `event_id` | string, format `uuid` | oui | Clé de déduplication. `uuid4` côté Python ; recopié en en-tête Kafka par Debezium ; `dropDuplicates(["event_id"])` dans `staging.py` ; identifiant d'alerte déterministe dans Spark Structured Streaming |
| `event_type` | string | oui | Ex. `order_created`, `payment_captured`, `stock_reserved`, `product_view` (liste complète : `docs/FLUX.md`, section 7) |
| `event_time` | string, format `date-time` | oui | Heure métier UTC ISO 8601 (`datetime.now(timezone.utc).isoformat()`) ; watermarks Spark Structured Streaming |
| `source` | string (exemples `orders-service`, `inventory-service`, `web`) | oui | Producteur logique |
| `schema_version` | integer ≥ 1 | oui | Toujours `1` aujourd'hui |
| `trace_id` | string | non | Identifiant OpenTelemetry de la requête d'origine (`current_trace_id()`), `null` pour le générateur |
| `payload` | object | oui | Données métier propres à l'`event_type` ; libre dans le schéma |

## 4. Fonctionnement technique et fonctionnel

- **Pattern outbox** (ADR-018) : `write_outbox(conn, aggregate_id, event_type, source, payload, aggregate_type=None)`
  insère l'enveloppe complète dans la colonne `payload` (`jsonb`) de la table `outbox` du schéma courant, **dans la
  transaction métier**. `aggregate_id` devient la clé Kafka, `aggregate_type` choisit le topic
  `watchstore.<aggregate_type>.v1` (EventRouter de Debezium, `data/kafka/connect/connectors/postgres-outbox.json`).
- **`table.expand.json.payload=true`** dans le connecteur est indispensable : sans lui, la valeur Kafka serait une
  chaîne JSON échappée et Spark Structured Streaming enverrait tout en DLQ.
- **Validation** : le schéma n'est **pas** validé à l'exécution ni en CI (`ci/validate_contracts.py` ne lit que
  OpenAPI et GraphQL). Côté Spark Structured Streaming, les requêtes DLQ envoient dans `<topic>.dlq` tout message illisible ou sans
  `event_id`, `event_time` ou `payload`. Côté Spark, `from_json` ignore les champs inconnus.
- **Évolution** : ajouter un champ facultatif reste compatible ; un changement incompatible demande
  `schema_version: 2` (et des consommateurs qui savent le lire) ou un nouveau topic `.v2`.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant O as Orders (Python)
  participant PG as PostgreSQL outbox
  participant D as Debezium
  participant K as Kafka
  participant F as Spark Streaming
  participant L as Lake
  O->>PG: INSERT outbox (payload = enveloppe) dans la transaction
  PG-->>D: WAL logique (publication watchstore_outbox)
  D->>K: watchstore.orders.v1, clé = aggregate_id, valeur = enveloppe
  K->>F: enveloppe (event_time -> watermark)
  K->>L: raw (value STRING) puis staging (from_json ENVELOPE, dédoublonnage event_id)
```

## 6. Démarrage et exécution

Rien à lancer. Les événements ne circulent qu'avec le profil `stream` (`make up-stream`) ; le lake les archive avec
le profil `lake` (`make up-lake`).

| Variable | Rôle | Défaut |
|---|---|---|
| `KAFKA_BOOTSTRAP` | Adresse Kafka des consommateurs (Spark Structured Streaming, lake) | `kafka:9092` |

## 7. Exemples pratiques

```bash
# Lire 3 enveloppes du topic des paiements
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic watchstore.payments.v1 --from-beginning --max-messages 3
# {"event_id":"…","event_type":"payment_captured","event_time":"2026-11-04T10:12:03.511+00:00",
#  "source":"payments-service","schema_version":1,"trace_id":"…","payload":{"order_id":"…","amount_cents":129000,…}}

# Valider un message à la main contre le schéma (si le paquet jsonschema est installé)
python3 -c "import json,jsonschema; jsonschema.validate(json.loads(open('msg.json').read()), json.load(open('contracts/events/event_envelope.schema.json')))"
```

| Je cherche… | Fichier |
|---|---|
| Le code qui fabrique l'enveloppe | `libs/python/watchstore_common/src/watchstore_common/events.py` |
| Le code Spark qui la lit | `data/spark-streaming/jobs/common.py` (`ENVELOPE`, `parse`) |
| Le schéma Spark équivalent | `data/lakehouse/jobs/staging.py`, constante `ENVELOPE` |
| Le contenu du `payload` par type | `docs/FLUX.md`, section 7 « Événements produits » |

## 8. Guide de navigation et de maintenance

- **Nouveau type d'événement** : aucune modification ici (le `payload` est libre) ; documenter son `payload` dans
  `docs/FLUX.md` et l'adapter dans les consommateurs (`data/spark-streaming/jobs/`, `staging.py`).
- **Nouveau champ d'enveloppe** : le mettre à jour ici, dans `events.py`, `ENVELOPE` de `data/spark-streaming/jobs/common.py`, `ENVELOPE` de
  `staging.py` et `generate.py` en même temps (règle « contrats d'abord »).
- **Messages en DLQ** : lire `watchstore.<topic>.v1.dlq` (`{"reason": ..., "raw": ...}`) ; cause la plus fréquente :
  enveloppe sérialisée en chaîne (option `expand.json.payload` absente du connecteur).
- **Logs** : `docker compose --profile stream logs spark-streaming`, `docker compose logs kafka-connect`.
- **Piège** : le service PHP (catalogue) ne produit aucun événement d'enveloppe ; il passe par le change
  stream MongoDB, hors contrat.

---
Liens : [README parent](../README.md)
