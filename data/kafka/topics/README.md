# data/kafka/topics

## 1. Présentation et rôle

Déclaration et création des topics Kafka. Le broker (`apache/kafka:${KAFKA_VERSION}` = 3.8.0, mode KRaft, un seul
nœud, profil `stream`) a `KAFKA_AUTO_CREATE_TOPICS_ENABLE=false` : **tout topic doit être déclaré ici**. Le
conteneur ponctuel `kafka-init` exécute `create-topics.sh` dès que le broker est sain, puis s'arrête.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["topics.txt"] --> S["create-topics.sh<br/>(kafka-init)"]
  S -->|"kafka-topics.sh --create --if-not-exists"| K[["kafka:9092"]]
  DZ["Debezium"] -->|orders, inventory, payments, shipments, catalog| K
  GEN["générateur de trafic"] -->|clickstream| K
  FB["Fluent Bit"] -->|audit| K
  FL["spark-streaming"] -->|alerts, *.dlq| K
  K --> FL & LK["lake raw_ingest"] & LG["services/logs-service (audit)"]
```

Montage : `./data/kafka/topics` → `/kafka:ro` dans `kafka-init` (`data/kafka/compose.yaml`). `lake-ingest` et
`spark-streaming` attendent la fin de `kafka-init` (`service_completed_successfully`).

## 3. Structure détaillée

```
data/kafka/topics/
├── create-topics.sh
└── topics.txt
```

| Fichier | Rôle |
|---|---|
| `topics.txt` | une ligne par topic : `nom partitions [option=valeur ...]` ; `#` = commentaire |
| `create-topics.sh` | point d'entrée de `kafka-init` : lit `topics.txt`, crée chaque topic manquant |

## 4. Fonctionnement technique et fonctionnel

| Topic | Part. | Options | Produit par | Consommé par |
|---|---|---|---|---|
| `watchstore.clickstream.v1` | 6 | rétention 7 j | générateur de trafic | Spark `abandoned_cart`, lake |
| `watchstore.orders.v1` | 3 | 30 j | Debezium (outbox orders) | lake |
| `watchstore.payments.v1` | 3 | 30 j | Debezium (outbox payments) | Spark `kpi_realtime`, `payment_failure_spike`, `order_peak`, `fraud_detection`, lake |
| `watchstore.inventory.v1` | 3 | 30 j | Debezium (outbox inventory) | Spark `low_stock_alert`, `warehouse_fill`, `kpi_realtime`, lake |
| `watchstore.shipments.v1` | 3 | 30 j | Debezium (outbox orders, `aggregate_type=shipments`) | lake |
| `watchstore.catalog.v1` | 1 | `cleanup.policy=compact` | Debezium (change stream MongoDB) | lake |
| `watchstore.alerts.v1` | 1 | 7 j | Spark Structured Streaming | lake |
| `watchstore.audit.v1` | 1 | 30 j | Fluent Bit | services/logs-service, lake |
| `watchstore.{clickstream,orders,payments,inventory}.v1.dlq` | 1 | 30 j | Spark Structured Streaming (messages illisibles) | inspection manuelle |

Facteur de réplication 1 (un seul broker). Une partition unique pour `audit.v1` garantit l'ordre du journal chaîné.
Les topics internes de Kafka Connect (`_connect_configs`, `_connect_offsets`, `_connect_status`) sont créés par
Kafka Connect, pas ici. Le détail des consommateurs (groupes) est dans [docs/FLUX.md](../../../docs/FLUX.md), section 8.

## 5. Flux de données et interactions

`create-topics.sh` : filtre les lignes vides et commentées, puis pour chaque ligne appelle
`/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists --topic <nom>
--partitions <n> --replication-factor 1 [--config <option>]...`, et affiche `topics prêts`.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `KAFKA_VERSION` | image du broker et de `kafka-init` | `3.8.0` |
| `KAFKA_EXTERNAL_PORT` | accès depuis l'hôte (`localhost:29092`) | `29092` |
| `KAFKA_BOOTSTRAP` | adresse interne utilisée par les clients | `kafka:9092` |

```bash
make up-stream                         # crée les topics au premier démarrage
docker compose run --rm kafka-init     # après l'ajout d'une ligne
```

## 7. Exemples pratiques

```bash
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe \
  --topic watchstore.payments.v1
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic watchstore.payments.v1.dlq --from-beginning --max-messages 5
```

## 8. Guide de navigation et de maintenance

- Ajouter un topic : une ligne dans `topics.txt` (convention `watchstore.<domaine>.v1`), puis
  `docker compose run --rm kafka-init`.
- Modifier partitions ou rétention d'un topic existant : `--if-not-exists` ne change rien ; utiliser
  `kafka-topics.sh --alter --partitions` ou `kafka-configs.sh --alter --add-config`, et mettre `topics.txt` à jour.
- Pièges : un producteur vers un topic non déclaré échoue (`UNKNOWN_TOPIC_OR_PARTITION`) ; les données sont dans le
  volume `kafkadata` (effacé par `make reset`).
- Logs : `docker compose logs kafka-init kafka`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
