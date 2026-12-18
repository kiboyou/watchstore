# Connecteurs Debezium

## 1. Présentation et rôle

Un fichier JSON par connecteur (`{"name": ..., "config": {...}}`), enregistré par `connect-init`
([`../register.sh`](../README.md)) auprès de Kafka Connect. Les mots de passe ne sont jamais écrits ici :
`${file:/run/secrets/connect.properties:CDC_DB_PWD}`. Les JSON ne pouvant pas contenir de commentaire, chaque
option est expliquée ci-dessous.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PG[("PostgreSQL<br/>orders/inventory/payments.outbox")] -->|"pgoutput, slot watchstore_outbox_slot"| A["watchstore-postgres-outbox"]
  A -->|"EventRouter : watchstore.${routedByValue}.v1"| K[["Kafka"]]
  MG[("MongoDB catalog.products")] -->|"change stream"| B["watchstore-mongo-catalog"]
  B -->|"RegexRouter : watchstore.catalog.v1"| K
```

## 3. Structure détaillée

```
data/kafka/connect/connectors/
├── mongo-catalog.json
└── postgres-outbox.json
```

| Fichier | Connecteur | Source → topic |
|---|---|---|
| `postgres-outbox.json` | `watchstore-postgres-outbox` (`io.debezium.connector.postgresql.PostgresConnector`) | 3 tables outbox → `watchstore.orders.v1`, `watchstore.inventory.v1`, `watchstore.payments.v1`, `watchstore.shipments.v1` |
| `mongo-catalog.json` | `watchstore-mongo-catalog` (`io.debezium.connector.mongodb.MongoDbConnector`) | `catalog.products` → `watchstore.catalog.v1` |

## 4. Fonctionnement technique et fonctionnel

### `postgres-outbox.json`

| Option | Valeur | Pourquoi |
|---|---|---|
| `plugin.name` | `pgoutput` | décodage logique natif de PostgreSQL (aucune extension) |
| `publication.name` / `publication.autocreate.mode` | `watchstore_outbox` / `disabled` | publication créée par `data/databases/postgres/sql/08_publication_cdc.sql` (svc_cdc n'a pas le droit de la créer) |
| `slot.name` | `watchstore_outbox_slot` | slot de réplication ; sa présence autorise la purge des outbox |
| `database.hostname`, `port`, `dbname`, `user` | `postgres`, `5432`, `watchstore`, `svc_cdc` | rôle `REPLICATION` créé à l'init |
| `database.password` | `${file:/run/secrets/connect.properties:CDC_DB_PWD}` | secret hors dépôt |
| `topic.prefix` | `cdc` | obligatoire, remplacé par le routage |
| `table.include.list` | `orders.outbox,inventory.outbox,payments.outbox` | seules les outbox sont capturées |
| `tombstones.on.delete` | `false` | la purge des outbox ne produit aucun message |
| `transforms.outbox.type` | `io.debezium.transforms.outbox.EventRouter` | routeur d'événements outbox |
| `table.field.event.id / key / type / payload` | `event_id`, `aggregate_id`, `event_type`, `payload` | colonnes de la table outbox |
| `table.expand.json.payload` | `true` | publie le `jsonb` comme objet JSON et non comme chaîne échappée (sinon Spark Structured Streaming rejette tout en DLQ) |
| `table.fields.additional.placement` | `event_type:header:event_type,event_id:header:event_id` | en-têtes Kafka |
| `route.by.field` / `route.topic.replacement` | `aggregate_type` / `watchstore.${routedByValue}.v1` | topic choisi par ligne |
| `key.converter` | `StringConverter` | clé = `aggregate_id` en texte |
| `value.converter` (+ `schemas.enable=false`) | `JsonConverter` | JSON simple, sans enveloppe de schéma |
| `producer.override.enable.idempotence` | `true` | pas de doublon en cas de nouvel essai du producteur |

### `mongo-catalog.json`

| Option | Valeur | Pourquoi |
|---|---|---|
| `mongodb.connection.string` | `mongodb://svc_cdc:${file:...:MONGO_CDC_PWD}@mongo:27017/?replicaSet=rs0&authSource=admin` | utilisateur créé par `data/databases/mongo/init/00_replica_and_users.js` |
| `collection.include.list` | `catalog.products` | seule collection capturée |
| `capture.mode` | `change_streams_update_full` | document complet à chaque mise à jour |
| `transforms.unwrap` | `ExtractNewDocumentState`, `add.fields=op,ts_ms` | document « à plat » + `__op`, `__ts_ms` |
| `transforms.route` | `RegexRouter` `.*` → `watchstore.catalog.v1` | un seul topic, compacté |
| `transforms.key` | `ExtractField$Key`, champ `id` | clé = identifiant du document |
| convertisseurs | `JsonConverter`, `schemas.enable=false` | JSON simple |

Ces messages **ne suivent pas** l'enveloppe commune `contracts/events/event_envelope.schema.json`.

## 5. Flux de données et interactions

Les connecteurs n'ont pas d'état dans le dépôt : leurs offsets sont dans le topic `_connect_offsets`, sous le nom
du connecteur. Au premier démarrage, Debezium fait un instantané des tables / de la collection, puis suit le flux.

## 6. Démarrage et exécution

Enregistrés automatiquement par `make up-stream` (`connect-init`). Après modification d'un JSON :
`docker compose --profile stream up connect-init`.

## 7. Exemples pratiques

```bash
python3 -m json.tool data/kafka/connect/connectors/postgres-outbox.json >/dev/null && echo "JSON valide"
docker compose exec kafka-connect curl -s localhost:8083/connectors/watchstore-postgres-outbox/config
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic watchstore.orders.v1 --from-beginning --max-messages 1 --property print.key=true --property print.headers=true
```

## 8. Guide de navigation et de maintenance

- Nouvelle table outbox : l'ajouter à `table.include.list` **et** à la publication (`08_publication_cdc.sql`, ou
  `ALTER PUBLICATION watchstore_outbox ADD TABLE ...` sur une base existante), puis déclarer son topic dans
  `data/kafka/topics/topics.txt` (création automatique désactivée).
- Changer le nom d'un connecteur fait repartir Debezium de zéro (nouvel instantané).

---
Parent : [data/kafka/connect](../README.md)
