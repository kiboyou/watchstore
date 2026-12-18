# docs/streaming/ : documentation des jobs temps réel

## 1. Présentation et rôle

Ce dossier documente les **traitements temps réel** de WatchStore : les sept jobs PySpark Structured Streaming
(12 requêtes dans un seul driver Spark) qui lisent les topics Kafka et produisent les KPI à la minute et les alertes
(rupture de stock, pic de refus de paiement, pic de commandes, panier abandonné, saturation d'entrepôt, fraude par
client de la boutique). Il précise pour chaque job son entrée, sa fenêtre ou son état, sa tolérance de retard, son
déclencheur, sa sortie et l'onglet du front qui l'affiche, ainsi que les garanties (écritures idempotentes, DLQ,
reprise après panne).

Le code est dans `data/spark-streaming/` ; ce dossier explique le comportement attendu. Choix du moteur : ADR-021.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  J["docs/streaming/jobs.md"] -->|"décrit"| SS["data/spark-streaming/jobs<br/>+ run_streaming.py"]
  K[["Kafka<br/>payments.v1, inventory.v1,<br/>clickstream.v1"]] --> SS
  SS -->|"upsert JDBC"| AN[("PostgreSQL analytics<br/>kpi_windows, alerts,<br/>warehouse_fill")]
  SS -->|"au moins une fois"| AL[["watchstore.alerts.v1<br/>+ *.dlq"]]
  AN --> DASH["data/dashboard-api<br/>(SSE vers le front,<br/>blocage fraude pour la boutique)"]
  AL -->|"archivage"| LAKE[("lake raw<br/>raw_ingest.py")]
  SS -->|"checkpoints"| MINIO[("MinIO<br/>watchstore-checkpoints")]
```

- **Entrant** : cité par `docs/FLUX.md` (section 9), `data/spark-streaming/README.md`, ADR-009 et ADR-021.
- **Sortant** : renvoie vers `data/spark-streaming/`, `data/spark-streaming/alert_rules.yaml` et
  `data/spark-streaming/compose.yaml`.

## 3. Structure détaillée

```
docs/streaming/
├── README.md
└── jobs.md
```

| Fichier | Rôle | Quand le lire |
|---|---|---|
| `jobs.md` | Tableau des 7 jobs (`kpi_realtime`, `low_stock_alert`, `payment_failure_spike`, `order_peak`, `abandoned_cart`, `warehouse_fill`, `fraud_detection`) et de leurs requêtes, KPI de `analytics.kpi_windows` (dont `stockout_rate`), alertes de `analytics.alerts` et `watchstore.alerts.v1`, détail du pic de commandes et de la fraude par client, consommateurs du topic d'alertes, garanties et reprise | Avant de modifier un job ou un seuil ; pour expliquer un KPI absent ou en retard |

## 4. Fonctionnement technique et fonctionnel

Résumé (détail dans `jobs.md` et `docs/FLUX.md`, section 9) :

| Job | Entrée | Fenêtre / état | Retard toléré | Sortie |
|---|---|---|---|---|
| `kpi_realtime` | `payments.v1` (+ `inventory.v1` pour `stockout_rate`) | fenêtre fixe 1 min en temps métier, mode update | 10 min | `analytics.kpi_windows` |
| `low_stock_alert` | `inventory.v1` | état « déjà alerté » par (produit, entrepôt), oublié après 7 j | | `analytics.alerts` + `alerts.v1` |
| `payment_failure_spike` | `payments.v1` | glissante 5 min, pas 1 min (au moins 5 refus et 30 %) | 2 min | idem |
| `order_peak` | `payments.v1` | 5 dernières min contre la moyenne des 30 précédentes (× 3, au moins 20) | 2 min | idem |
| `abandoned_cart` | `clickstream.v1` | session de 30 min d'inactivité, panier d'au moins 100 € | 5 min | idem |
| `warehouse_fill` | `inventory.v1` | unités par produit, une valeur par minute, alerte au-dessus de 90 % | | `analytics.warehouse_fill` + alerte |
| `fraud_detection` | `payments.v1` | par client : glissante 10 min et historique des montants | 2 min | `analytics.alerts` + `alerts.v1` |

Garanties : PostgreSQL exactement une fois en effet (upsert, `ON CONFLICT`, identifiant d'alerte déterministe) ;
Kafka (`watchstore.alerts.v1`, `<topic>.dlq`) au moins une fois ; checkpoints dans MinIO.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant P as Payments (outbox)
  participant K as Kafka payments.v1
  participant S as kpi_payments
  participant A as analytics.kpi_windows
  participant D as API Dashboard
  P->>K: payment_captured (via Debezium)
  loop toutes les 10 s
    K->>S: offsets suivants
    S->>S: total de chaque minute touchée (watermark 10 min)
    S->>A: upsert (window_start, metric)
  end
  D->>A: GET /v1/dashboard/summary
```

## 6. Démarrage et exécution

Profil `stream` : `make up-stream`. Interface Spark : http://localhost:4040 (onglet Structured Streaming). État des
12 requêtes : `docker compose exec spark-streaming curl -s localhost:9108/status`.

| Variable | Rôle | Défaut |
|---|---|---|
| `SPARK_UI_PORT` | port de l'interface Spark | `4040` |
| `SPARK_DRIVER_MEMORY` | tas de la JVM du driver | `768m` |
| `ALERT_PAYMENT_MIN_FAILURES`, `ALERT_PAYMENT_MIN_RATIO`, `ALERT_CART_MIN_CENTS`, `ALERT_WAREHOUSE_PCT`, `ALERT_ORDER_PEAK_*`, `ALERT_FRAUD_*` | seuils des alertes, déclarés dans `.env.example` et passés au conteneur `spark-streaming` ; recréer le conteneur après modification | valeurs de `.env.example` = défauts du code = `alert_rules.yaml` ; vide ou absente = défaut du code |

## 7. Exemples pratiques

```bash
make demo-rupture     # rafale de ventes sur une série limitée : alerte low_stock en direct
make demo-refus       # paiements refusés : payment_failure_spike après environ 2 min
make chaos-spark && make check-counts   # arrêt brutal du driver, reprise : écart attendu 0
docker compose exec postgres psql -U postgres -d watchstore \
  -c "SELECT metric, max(window_start), sum(value) FROM analytics.kpi_windows GROUP BY 1"
```

## 8. Guide de navigation et de maintenance

- **Nouveau job** : module dans `data/spark-streaming/jobs/` avec `QUERIES`, ajout à `jobs/__init__.py`, ligne dans le
  tableau de `jobs.md` et dans `docs/FLUX.md`.
- **Nouveau seuil** : `Thresholds` de `jobs/common.py`, variable dans `.env.example` et dans
  `data/spark-streaming/compose.yaml`, puis `alert_rules.yaml` (référence documentaire) et `jobs.md`.
- **Logs** : `docker compose logs spark-streaming` ; métriques `watchstore_streaming_*` dans Prometheus (port 9108).
- **Rejouer une requête depuis le début** : effacer son dossier dans `watchstore-checkpoints/spark-streaming`.

---
Liens : [README parent](../README.md) · [jobs.md](jobs.md) · [data/spark-streaming](../../data/spark-streaming/README.md)
