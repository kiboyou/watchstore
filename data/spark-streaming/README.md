# data/spark-streaming : temps réel en PySpark Structured Streaming

## 1. Présentation et rôle

Les services publient leurs événements dans Kafka. Spark Structured Streaming les lit pour les chiffres et les
alertes. Les résultats vont dans le schéma PostgreSQL `analytics`, lu par l'API Dashboard en lecture seule.

Le dossier contient 7 jobs, tous lancés par un seul driver. Leurs sorties forment un contrat pour le reste de la
plateforme : tables `analytics`, topic d'alertes, identifiants déterministes, variables `ALERT_*` et leurs défauts.

| Job (module) | Lit | Écrit |
|---|---|---|
| `kpi_realtime` | payments, inventory | `kpi_windows` : `orders_count`, `revenue_cents`, `payment_failures`, `stockout_rate` |
| `low_stock_alert` | inventory | alerte `low_stock` |
| `payment_failure_spike` | payments | alerte `payment_failure_spike` |
| `abandoned_cart` | clickstream | alerte `abandoned_cart` |
| `warehouse_fill` | inventory | `warehouse_fill`, alerte `warehouse_saturation` |
| `order_peak` | payments | alerte `order_peak` |
| `fraud_detection` | payments | alertes `fraud_*` |

Les alertes vont dans `analytics.alerts` et dans le topic `watchstore.alerts.v1`. Les messages illisibles vont dans
`<topic>.dlq`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  K[["Kafka<br/>payments, inventory, clickstream"]] --> D["spark-streaming<br/>1 driver, 12 requêtes"]
  D -->|"foreachBatch, upsert JDBC"| A[("PostgreSQL analytics<br/>kpi_windows, alerts, warehouse_fill")]
  D -->|"alertes JSON"| AL[["watchstore.alerts.v1"]]
  D -->|"messages illisibles"| DLQ[["topic.dlq"]]
  D -->|"checkpoints, état"| M[("MinIO<br/>watchstore-checkpoints/spark-streaming")]
  A --> API["API Dashboard"]
  D -->|"/status, /metrics :9108"| API
  D -->|"/metrics"| P["Prometheus"]
```

Un seul processus Spark en mode local (`local[2]`) fait tourner toutes les requêtes. Il n'y a qu'une JVM, de taille
fixée. Aucun worker Python n'est lancé : il n'y a pas d'UDF.

## 3. Structure détaillée

```
data/spark-streaming/
├── README.md
├── compose.yaml            service spark-streaming (profil stream)
├── pyproject.toml          dépendances des tests et de la CI
├── alert_rules.yaml        référence des seuils (non lue par le code)
├── run_streaming.py        point d'entrée : démarre toutes les requêtes
├── jobs/
│   ├── __init__.py         JOBS : les 7 modules
│   ├── common.py           enveloppe, DLQ, seuils, sinks, état, classe Query
│   ├── kpi_realtime.py
│   ├── low_stock_alert.py
│   ├── payment_failure_spike.py
│   ├── abandoned_cart.py
│   ├── warehouse_fill.py
│   ├── order_peak.py
│   ├── fraud_detection.py
│   ├── dead_letters.py     une requête DLQ par topic lu
│   └── monitoring.py       /metrics et /status sur le port 9108
└── tests/                  pytest sur un Spark local
```

| Requête | Topic | Transformation Spark | Mode | Déclencheur |
|---|---|---|---|---|
| `kpi_payments` | fenêtre fixe 1 min, watermark 10 min | update | 10 s |
| `kpi_stockout` | règle à état (dernier disponible par couple) | append | 10 s |
| `low_stock_alert` | règle à état (seuil franchi, réarmement) | append | 10 s |
| `payment_failure_spike` | fenêtre glissante 5 min / 1 min, watermark 2 min | append | 10 s |
| `abandoned_cart` | `session_window` 30 min, watermark 5 min | append | 10 s |
| `warehouse_fill` | règle à état (unités par produit) | append | 1 s (cible logistics : écran p95 < 5 s) |
| `order_peak` | fenêtre fixe 1 min, puis règle à état | append | 10 s |
| `fraud_velocity` | fenêtre glissante 10 min / 1 min par client | append | 5 s |
| `fraud_amount` | règle à état (historique par client) | append | 5 s |
| `dlq_payments`, `dlq_inventory`, `dlq_clickstream` | chaque topic | messages invalides | append | 60 s |

## 4. Fonctionnement technique et fonctionnel

**Lecture.** Chaque requête lit son topic avec `read_committed`. Les offsets sont dans le checkpoint de la requête,
pas dans un groupe de consommateurs Kafka. Au premier démarrage, la lecture part du début du topic.
`maxOffsetsPerTrigger` (20 000) borne un rattrapage.

**Enveloppe.** `common.parse` lit `event_id`, `event_type`, `event_time` et `payload`
(`contracts/events/event_envelope.schema.json`). Un message sans ces champs, ou illisible, est écarté. La requête
DLQ du topic l'écrit dans `<topic>.dlq` sous la forme `{"reason": ..., "raw": ...}`.

**KPI pendant la minute.** `kpi_payments` est une agrégation par fenêtre d'une minute en mode update. Toutes les
10 s, le micro-lot donne le TOTAL de chaque minute touchée. Il est écrit par upsert sur `(window_start, metric)`. Le
chiffre d'affaires d'une minute apparaît donc au plus tard une dizaine de secondes après un paiement. Il est
corrigé par les paiements en retard jusqu'à la clôture de la fenêtre (watermark de 10 min). Rien n'est compté
deux fois : la dernière valeur remplace la précédente.

**Règles séquentielles.** Seuil franchi puis réarmé, historique d'un client, pic par rapport à une moyenne : ces
règles demandent un état par clé lu dans l'ordre. Elles tournent dans `foreachBatch`, sur le driver (quelques
lignes par micro-lot). Leur état est un fichier JSON par micro-lot, à côté du checkpoint
(`<checkpoint>/<requête>/state/<batch_id>.json`). Un micro-lot rejoué repart de l'état du lot précédent : le
résultat est le même.

**Identifiants d'alerte.** SHA-1 de `type|sujet|déclencheur`. Avec `ON CONFLICT (alert_id) DO
NOTHING`, un rejeu ne crée jamais de doublon en base.

**Garanties (ADR-009).**

| Sortie | Garantie | Comment |
|---|---|---|
| `kpi_windows`, `warehouse_fill` | exactement une fois en effet | upsert sur la clé naturelle ; micro-lot rejoué avec les mêmes offsets |
| `alerts` | identifiant déterministe et `ON CONFLICT DO NOTHING` |
| `watchstore.alerts.v1`, `*.dlq` | au moins une fois | le sink Kafka de Spark n'est pas transactionnel ; dédoublonner par `alertId` |

Un message d'alerte peut donc être republié après une panne. Personne ne consomme ce topic en temps réel (le lake l'archive) : l'écart est assumé.

**Garanties et limites.**

- Fenêtres de session, glissantes et fixes : mêmes règles. Les fenêtres en mode append sont évaluées à leur
  clôture, au micro-lot qui suit le passage du watermark.
- `stockout_rate` et `warehouse_fill` : une valeur par minute où le stock a bougé, écrite au micro-lot (sans
  attendre la fin de la minute) puis remplacée si la minute bouge encore.
- `batch_id` de `kpi_windows` vaut le numéro du micro-lot Spark.
- La DLQ est écrite une fois par topic (et non une fois par job).
- Le retard des consommateurs (écran Flux) ne montre pas les jobs temps réel : Spark ne valide pas d'offsets dans
  un groupe Kafka. L'avancement se lit dans `/status` et les métriques `watchstore_streaming_*`.
- Changer `ALERT_FRAUD_WINDOW_MIN` change l'état de `fraud_velocity` : effacer son checkpoint.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant P as payments-service (outbox)
  participant K as Kafka payments.v1
  participant S as kpi_payments
  participant M as MinIO (checkpoint)
  participant A as analytics.kpi_windows
  P->>K: payment_captured (Debezium)
  loop toutes les 10 s
    S->>K: offsets suivants
    S->>S: total de chaque minute touchée
    S->>A: upsert (window_start, metric)
    S->>M: commit du micro-lot
  end
```

Après un arrêt brutal, le micro-lot non commité est rejoué avec les mêmes offsets. Les écritures idempotentes
donnent le même résultat.

## 6. Démarrage et exécution

```bash
make up-stream                          # démarre aussi spark-streaming
docker compose logs -f spark-streaming
```

Le conteneur lance `spark-submit run_streaming.py` avec les jars Kafka, S3A et JDBC (cache dans le volume
`streaming-ivy`). Si une requête échoue, le processus s'arrête et Docker le relance.

| Variable | Rôle | Défaut |
|---|---|---|
| `KAFKA_BOOTSTRAP` | `kafka:9092` |
| `ANALYTICS_JDBC_URL`, `ANALYTICS_DB_PWD` | PostgreSQL, rôle `svc_analytics` | compose |
| `MINIO_STREAMING_KEY`, `MINIO_STREAMING_SECRET`, `MINIO_ENDPOINT` | S3A vers MinIO | compose |
| `STREAMING_CHECKPOINTS` | `s3a://watchstore-checkpoints/spark-streaming` |
| `SPARK_DRIVER_MEMORY` | `768m` |
| `STREAMING_JAVA_OPTS` | compose |
| `SPARK_UI_PORT` | `4040` |
| `ALERT_*` | seuils (voir `alert_rules.yaml`) | défauts du code |

Mémoire mesurée sous trafic : environ 1,1 à 1,25 Go pour le conteneur (limite 1,5 Go).

Tests (Java 17 et pyspark 3.5.2 requis, ou l'image `watchstore/lake:dev`) :

```bash
cd data/spark-streaming && pytest -q
docker run --rm -u root -v "$PWD:/src:ro" --entrypoint bash watchstore/lake:dev -c \
  'cp -r /src /tmp/s && cd /tmp/s && pip3 install -q "pytest<9" && \
   PYTHONPATH=/opt/spark/python:$(ls /opt/spark/python/lib/py4j-*.zip) python3 -m pytest -q'
```

## 7. Exemples pratiques

```bash
docker compose exec spark-streaming curl -s localhost:9108/status      # état des 12 requêtes
docker compose exec postgres psql -U postgres -d watchstore -c \
  "SELECT metric, window_start, value, batch_id FROM analytics.kpi_windows ORDER BY computed_at DESC LIMIT 6"
make demo-rupture                                                       # alerte low_stock en direct
bash tools/chaos/kill_spark_streaming.sh && make check-counts           # reprise sur checkpoint, écart 0
```

| Pour… | Ouvrir |
|---|---|
| Changer un seuil | `.env` puis `make up-stream` |
| Ajouter un job | un module dans `jobs/` avec `QUERIES`, puis l'ajouter à `jobs/__init__.py` |
| Ajouter un type d'alerte | le module, puis le `CHECK` de `data/databases/postgres/sql/05_analytics.sql` |

## 8. Guide de navigation et de maintenance

- Une requête en échec arrête tout le processus : lire la première trace `ERROR` des logs.
- Rejouer tout l'historique d'une requête : effacer son dossier dans `watchstore-checkpoints/spark-streaming`.
- Le code doit rester compatible Python 3.8 (image `spark:3.5.2-python3`).
- Les tests utilisent une source de fichiers et `availableNow` : chaque ajout relance la requête depuis son
  checkpoint, comme une reprise.

---
Liens : [alert_rules.yaml](alert_rules.yaml) · [API Dashboard](../dashboard-api/README.md) · [lakehouse](../lakehouse/README.md)
