# data/kafka/ : transport des événements (Kafka et Debezium)

## 1. Présentation et rôle

Kafka relie les données des services. Les services n'écrivent jamais directement dans Kafka : ils écrivent
l'événement dans leur table `outbox`, dans la même transaction que la donnée. **Debezium** (Kafka Connect) lit le WAL
de PostgreSQL et le change stream de MongoDB, puis publie dans les topics `watchstore.<domaine>.v1`. Spark Structured
Streaming, le lakehouse et le service Logs lisent ces topics.

Ce dossier contient le fichier Compose de la couche (profil `stream`) et la configuration des deux sous-composants :

| Sous-dossier | Rôle | README |
|---|---|---|
| `topics/` | `topics.txt` (12 topics déclarés) et `create-topics.sh` (création idempotente) | [topics/README.md](topics/README.md) |
| `connect/` | `register.sh` et `connectors/*.json` (2 connecteurs Debezium) | [connect/README.md](connect/README.md) |

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph SRC["Sources"]
    PG[("PostgreSQL<br/>tables outbox")]
    MG[("MongoDB<br/>catalog.products")]
    GEN["générateur de trafic<br/>(clickstream)"]
    FB["Fluent Bit<br/>(category=audit)"]
  end
  PG -->|"WAL logique"| KC["kafka-connect<br/>(Debezium)"]
  MG -->|"change stream"| KC
  KC --> K[["kafka<br/>topics.txt"]]
  GEN --> K
  FB -->|"watchstore.audit.v1"| K
  K --> SS["spark-streaming<br/>(data/spark-streaming)"]
  K --> LI["lake-ingest<br/>(data/lakehouse)"]
  K --> LOGS["logs<br/>(journal d'audit)"]
  SS -->|"watchstore.alerts.v1, *.dlq"| K
```

## 3. Structure détaillée

```
data/kafka/
├── README.md
├── compose.yaml        kafka, kafka-init, kafka-connect, connect-init (profil stream)
├── topics/             topics.txt, create-topics.sh
└── connect/            register.sh, connectors/postgres-outbox.json, connectors/mongo-catalog.json
```

| Conteneur | Image | Rôle | Port hôte |
|---|---|---|---|
| `kafka` | `apache/kafka:${KAFKA_VERSION}` | broker KRaft unique, `KAFKA_AUTO_CREATE_TOPICS_ENABLE=false`, volume `kafkadata` | 29092 (`KAFKA_EXTERNAL_PORT`) |
| `kafka-init` (ponctuel) | `apache/kafka:${KAFKA_VERSION}` | crée les topics de `topics/topics.txt` puis s'arrête | aucun |
| `kafka-connect` | `quay.io/debezium/connect:${DEBEZIUM_VERSION}` | Debezium ; monte `secrets/connect.properties` | aucun |
| `connect-init` (ponctuel) | `curlimages/curl:8.10.1` | enregistre chaque `connect/connectors/*.json` puis s'arrête | aucun |

Topics déclarés (`topics/topics.txt`) : `clickstream` (6 partitions, 7 j), `orders`, `payments`, `inventory`,
`shipments` (3 partitions, 30 j), `catalog` (compacté), `alerts` (7 j), `audit` (30 j), et une DLQ `.dlq` pour
`clickstream`, `orders`, `payments` et `inventory`.

## 4. Fonctionnement technique et fonctionnel

- **Écouteurs** : `PLAINTEXT://kafka:9092` sur le réseau Docker, `EXTERNAL://localhost:29092` depuis la machine.
- **Un seul broker** : facteur de réplication 1 partout (topics internes de Connect compris).
- **Mémoire bornée** : `KAFKA_HEAP_OPTS=-Xms256m -Xmx512m`, `HEAP_OPTS=-Xms128m -Xmx512m` pour Debezium. Sans
  ces valeurs, chaque JVM prend ses défauts (jusqu'au quart de la RAM de la VM).
- **Outbox** : le connecteur `postgres-outbox.json` utilise l'`EventRouter` de Debezium et publie dans
  `watchstore.<aggregate_type>.v1`. Le connecteur `mongo-catalog.json` publie `watchstore.catalog.v1`.
- **Secrets** : les mots de passe des connecteurs sont lus dans `secrets/connect.properties` (généré par
  `make init`), jamais écrits dans les JSON.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant S as Service (orders, inventory, payments)
  participant PG as PostgreSQL
  participant D as Debezium
  participant K as Kafka
  participant SS as spark-streaming
  S->>PG: donnée + ligne outbox (même transaction)
  PG-->>D: WAL logique (publication watchstore_outbox)
  D->>K: watchstore.<domaine>.v1
  K-->>SS: lecture read_committed (offsets dans le checkpoint)
```

Ordre de démarrage : `kafka` (sain) puis `kafka-init` ; `kafka-connect` attend Kafka, PostgreSQL et MongoDB, puis
`connect-init`. `spark-streaming` et `lake-ingest` attendent la fin de `kafka-init`.

## 6. Démarrage et exécution

```bash
make up-stream                      # socle + Kafka, Debezium, Spark Structured Streaming
```

| Variable | Rôle | Défaut |
|---|---|---|
| `KAFKA_VERSION`, `DEBEZIUM_VERSION` | versions des images | `.env.example` |
| `KAFKA_EXTERNAL_PORT` | Kafka depuis la machine | `29092` |
| `KAFKA_BOOTSTRAP` | adresse interne | `kafka:9092` |
| `CDC_DB_PWD`, `MONGO_CDC_PWD` | comptes de lecture de Debezium (dans `secrets/connect.properties`) | générés par `make init` |

## 7. Exemples pratiques

```bash
docker compose --profile stream exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker compose --profile stream exec kafka-connect curl -s 'localhost:8083/connectors?expand=status'
docker compose --profile stream run --rm kafka-init        # après ajout d'une ligne dans topics.txt
docker compose --profile stream up connect-init            # réapplique les connecteurs
```

| Besoin | Fichier |
|---|---|
| Ajouter un topic | `topics/topics.txt` |
| Publier les événements d'un nouveau schéma | `data/databases/postgres/sql/08_publication_cdc.sql` + `connect/connectors/postgres-outbox.json` |
| Changer la mémoire de Kafka ou de Debezium | `compose.yaml` (`KAFKA_HEAP_OPTS`, `HEAP_OPTS`) |

## 8. Guide de navigation et de maintenance

- Un service du profil `stream` n'est visible qu'avec ce profil : `docker compose logs kafka` sans `--profile stream`
  peut répondre « no such service ». Les cibles `make` passent les profils nécessaires.
- Sans le profil `stream`, aucun événement ne quitte les tables `outbox` et le journal d'audit reste vide.
- Logs : `make logs s=kafka`, `make logs s=kafka-connect`.
- Détail des topics, de l'enveloppe et des DLQ : [docs/FLUX.md](../../docs/FLUX.md), sections 7 et 8.

---
Liens : [README parent (data/)](../README.md) · [topics](topics/README.md) · [connect](connect/README.md) ·
[connecteurs](connect/connectors/README.md) · [spark-streaming](../spark-streaming/README.md)
