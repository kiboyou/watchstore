# data/kafka/connect

## 1. Présentation et rôle

Connecteurs Debezium (outbox PostgreSQL, change stream MongoDB) et leur enregistrement. Kafka Connect tourne dans
le conteneur `kafka-connect` (image `quay.io/debezium/connect:${DEBEZIUM_VERSION}` = 2.7, profil `stream`) ; le
conteneur ponctuel `connect-init` (image `curlimages/curl:8.10.1`) exécute `register.sh` pour lui envoyer chaque
connecteur. Décision : ADR-018 (outbox + CDC plutôt qu'une double écriture base + Kafka).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  CI["connect-init<br/>register.sh"] -->|"POST /connectors (HTTP :8083)"| KC["kafka-connect (Debezium)"]
  PG[("PostgreSQL<br/>publication watchstore_outbox")] -->|"WAL logique, svc_cdc"| KC
  MG[("MongoDB rs0<br/>catalog.products")] -->|"change stream, svc_cdc"| KC
  KC -->|"watchstore.orders|inventory|payments|shipments.v1"| K[["Kafka"]]
  KC -->|"watchstore.catalog.v1"| K
  SEC["secrets/connect.properties"] -->|"FileConfigProvider"| KC
```

Montages : `./data/kafka/connect` → `/kc:ro` dans `connect-init` ; `./secrets/connect.properties` →
`/run/secrets/connect.properties:ro` dans `kafka-connect`. Kafka Connect n'a pas de port publié sur l'hôte.

## 3. Structure détaillée

```
data/kafka/connect/
├── register.sh
└── connectors/
    ├── mongo-catalog.json
    └── postgres-outbox.json
```

| Fichier | Rôle |
|---|---|
| `register.sh` | point d'entrée de `connect-init` : attend l'API, POST chaque JSON, remplace un connecteur existant (409) |
| [connectors/](connectors/README.md) | un JSON par connecteur (`postgres-outbox.json`, `mongo-catalog.json`) |

## 4. Fonctionnement technique et fonctionnel

- Kafka Connect stocke sa configuration, ses offsets et son état dans `_connect_configs`, `_connect_offsets`,
  `_connect_status` (groupe `watchstore-connect`, réplication 1).
- `CONNECT_CONFIG_PROVIDERS=file` : `${file:/run/secrets/connect.properties:CDC_DB_PWD}` dans un JSON est remplacé
  par la valeur du fichier au moment de l'exécution ; les JSON du dépôt ne contiennent aucun mot de passe.
- `register.sh` : boucle `until curl -sf http://kafka-connect:8083/connectors` ; pour chaque fichier, `POST`. Sur
  409, extrait `name` du JSON, `DELETE /connectors/<name>`, attend 2 s et reposte. Les offsets étant rangés sous le
  nom du connecteur, Debezium reprend là où il s'était arrêté. Tout autre code que 201 arrête le script (code 1).

## 5. Flux de données et interactions

1. Un service écrit une ligne `outbox` dans la même transaction que sa donnée.
2. Debezium la lit dans le WAL (slot `watchstore_outbox_slot`) ; l'`EventRouter` publie le `payload` dans
   `watchstore.<aggregate_type>.v1`, clé = `aggregate_id`, en-têtes `event_type`, `event_id`.
3. Pour le catalogue : chaque modification de `catalog.products` part, document complet, dans `watchstore.catalog.v1`.

Détail des options : [connectors/README.md](connectors/README.md) et [docs/FLUX.md](../../../docs/FLUX.md), section 7.

## 6. Démarrage et exécution

| Variable / fichier | Rôle | Défaut |
|---|---|---|
| `DEBEZIUM_VERSION` | image Kafka Connect | `2.7` |
| `secrets/connect.properties` | `CDC_DB_PWD`, `MONGO_CDC_PWD` (généré par `make init`) | — |
| `CDC_DB_PWD`, `MONGO_CDC_PWD` | mots de passe de `svc_cdc` côté PostgreSQL et MongoDB | `CHANGE_ME` |

```bash
make up-stream
docker compose --profile stream up connect-init     # réappliquer les JSON après modification
```

## 7. Exemples pratiques

```bash
docker compose exec kafka-connect curl -s 'localhost:8083/connectors?expand=status'
# {"watchstore-postgres-outbox":{"status":{"connector":{"state":"RUNNING"},...}}, "watchstore-mongo-catalog":{...}}
docker compose logs connect-init
# /kc/connectors/mongo-catalog.json : OK
# /kc/connectors/postgres-outbox.json : OK
docker compose exec kafka-connect curl -s -X POST localhost:8083/connectors/watchstore-postgres-outbox/restart
```

## 8. Guide de navigation et de maintenance

- Nouveau connecteur : un JSON dans `connectors/` ; mot de passe dans `secrets/connect.properties` via
  `${file:...}` ; relancer `connect-init`.
- Pièges : `connect-init` dépend de `kafka-connect` démarré, pas prêt : le script attend lui-même l'API. Un
  connecteur `FAILED` après un `make reset` partiel (base effacée mais pas Kafka) : supprimer le connecteur et
  relancer `connect-init`. Les KPI restent à zéro si `expand.json.payload` manque (messages en DLQ).
- Logs : `docker compose logs kafka-connect` (erreurs Debezium), `docker compose logs connect-init`.

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md) · Sous-dossier : [connectors](connectors/README.md)
