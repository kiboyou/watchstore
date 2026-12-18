# Jobs temps réel (PySpark Structured Streaming)

Code : `data/spark-streaming/jobs/`, un module par job. Point d'entrée : `data/spark-streaming/run_streaming.py`, qui
démarre les 12 requêtes dans **un seul driver Spark** (conteneur `spark-streaming`, profil `stream`). Interface Spark :
http://localhost:4040 (onglet Structured Streaming). État des requêtes : `/status` sur le port 9108.

Les 7 jobs (choix du moteur : ADR-021) écrivent dans les tables `analytics` et le topic d'alertes, avec des
identifiants d'alerte déterministes et des seuils réglés par les variables `ALERT_*`. Ajouter un job = un module dans
`jobs/` qui expose `QUERIES`, puis l'ajouter à `jobs/__init__.py`.

| Job (module) | Requête(s) | Entrée | Transformation | Retard toléré | Déclencheur | Sortie | Onglet |
|---|---|---|---|---|---|---|---|
| `kpi_realtime` | `kpi_payments` | payments.v1 | fenêtre fixe 1 min (temps métier), mode update | 10 min | 10 s | analytics.kpi_windows (upsert) | Vue d'ensemble |
| `kpi_realtime` | `kpi_stockout` | inventory.v1 | règle à état : dernier disponible par (produit, entrepôt), une valeur par minute où le stock a bougé | | 10 s | analytics.kpi_windows (`stockout_rate`) | Vue d'ensemble |
| `low_stock_alert` | `low_stock_alert` | inventory.v1 | règle à état « déjà alerté » par (produit, entrepôt), oublié après 7 j | | 10 s | analytics.alerts + alerts.v1 | Vue d'ensemble |
| `payment_failure_spike` | `payment_failure_spike` | payments.v1 | fenêtre glissante 5 min, pas 1 min | 2 min | 10 s | analytics.alerts + alerts.v1 | Vue d'ensemble |
| `order_peak` | `order_peak` | payments.v1 | fenêtre fixe 1 min, puis 5 dernières min contre les 30 min précédentes (règle à état) | 2 min | 10 s | analytics.alerts + alerts.v1 | Vue d'ensemble |
| `abandoned_cart` | `abandoned_cart` | clickstream.v1 | `session_window` de 30 min d'inactivité | 5 min | 10 s | analytics.alerts + alerts.v1 | Vue d'ensemble |
| `warehouse_fill` | `warehouse_fill` | inventory.v1 | règle à état : unités par produit, une valeur par minute où le stock a bougé | | 1 s | analytics.warehouse_fill + alerte > 90 % | Logistique |
| `fraud_detection` | `fraud_velocity`, `fraud_amount` | payments.v1 (événements portant un `customer_id`) | par client : fenêtre glissante 10 min, pas 1 min ; état « paiements acceptés, somme » | 2 min | 5 s | analytics.alerts (`subject_id` = `customer_id`) + alerts.v1 | Vue d'ensemble ; boutique (blocage à la caisse) |
| `dead_letters` | `dlq_payments`, `dlq_inventory`, `dlq_clickstream` | chaque topic lu | messages sans enveloppe valide | | 60 s | `<topic>.dlq` | |

Les règles à état (seuil franchi puis réarmé, historique d'un client, pic par rapport à une moyenne) tournent dans
`foreachBatch`, sur le driver. Leur état est un fichier JSON par micro-lot à côté du checkpoint
(`<checkpoint>/<requête>/state/<batch_id>.json`).

## KPI : `analytics.kpi_windows`

Toutes les lignes viennent du job `kpi_realtime` (requêtes `kpi_payments` et `kpi_stockout`), par un upsert JDBC
(`ON CONFLICT (window_start, metric) DO UPDATE`).

| Métrique | Calcul | Lu par l'API |
|---|---|---|
| `orders_count` | nombre de `payment_captured` dans la minute | somme depuis minuit |
| `revenue_cents` | somme des `amount_cents` capturés dans la minute | somme depuis minuit |
| `payment_failures` | nombre de `payment_refused` dans la minute | somme depuis minuit |
| `stockout_rate` | couples produit × entrepôt dont `available <= 0` / couples connus, entre 0 et 1 (4 décimales) | dernière valeur |

- `avg_basket_cents` est autorisée par la table mais **n'est pas écrite par le streaming** : l'API Dashboard la
  calcule (CA / commandes) à partir des sommes ci-dessus.
- `batch_id` vaut le numéro du micro-lot Spark qui a écrit la ligne. Ce n'est pas lui qui garantit l'idempotence,
  c'est la clé `(window_start, metric)`.
- `kpi_payments` est en mode update : toutes les 10 s, le micro-lot écrit le TOTAL de chaque minute touchée. Le
  chiffre d'affaires de la minute en cours apparaît donc environ 10 s après un paiement, puis il est corrigé par les
  paiements en retard jusqu'à la clôture de la fenêtre (watermark de 10 min). La dernière valeur remplace la précédente.

### Taux de rupture (`stockout_rate`)

Chaque événement de `inventory.v1` (`stock_reserved`, `stock_released`, `stock_shipped`, `stock_changed`)
porte l'état complet de la ligne, dont `available` (= `on_hand - reserved`). La requête `kpi_stockout` (règle à état
sur le driver, 74 couples au seed, volume faible) garde par couple le disponible le plus récent en temps métier. Un
événement plus ancien que celui déjà retenu pour son couple est ignoré. Elle écrit la valeur de chaque minute où au
moins un événement de stock est arrivé, dès le micro-lot (sans attendre la fin de la minute), puis la remplace si la
minute bouge encore. Sans mouvement, rien n'est écrit et l'API garde la dernière valeur, qui reste exacte.

Au premier démarrage (sans checkpoint), toutes les requêtes lisent leur topic **depuis le début de la rétention**
(`startingOffsets=earliest`) : pour `kpi_stockout`, l'état de tous les couples est donc reconstruit par relecture et
les minutes déjà écrites sont réécrites (upsert). Une reprise sur checkpoint repart des offsets du checkpoint.

Limite : le dénominateur ne compte que les couples ayant émis **au moins un événement** dans la rétention Kafka.
Le stock initial (`data/databases/postgres/sql/07_seed_reference.sql`) est inséré sans événement : un couple jamais
mouvementé n'est pas compté tant qu'il ne bouge pas.

## Alertes : `analytics.alerts` et `watchstore.alerts.v1`

Toutes les alertes passent par `jobs/common.py` : PostgreSQL (`ON CONFLICT (alert_id) DO NOTHING`, exactement une
fois en effet) et Kafka (`publish_alerts`, **au moins une fois** : le sink Kafka de Spark n'est pas transactionnel).
`alert_id` = SHA-1 de `type|sujet|déclencheur`, déterministe : un rejeu ne crée pas de doublon en
base, et un consommateur du topic dédoublonne par `alertId`.
Seuils : variables `ALERT_*` lues par `jobs/common.py` (`Thresholds`, vide ou absente = défaut du code). Elles sont
déclarées dans `.env.example` avec les défauts du code et passées au conteneur `spark-streaming`
(`data/spark-streaming/compose.yaml`). Changer un seuil : modifier `.env`, puis recréer le conteneur (`make up-stream`).
`data/spark-streaming/alert_rules.yaml` est la référence documentaire de ces défauts : il n'est pas lu par le code et
doit rester identique au code. Exception : changer `ALERT_FRAUD_WINDOW_MIN` change l'état de `fraud_velocity`, il faut
effacer son checkpoint.

| Type | Job | Gravité | Sujet | Règle | Variables (défaut) |
|---|---|---|---|---|---|
| `low_stock` | `low_stock_alert` | `warning`, `critical` si disponible 0 | product_id | `available <= reorder_threshold`, une alerte par passage sous le seuil | aucune (seuil propre à chaque produit) |
| `payment_failure_spike` | `payment_failure_spike` | `critical` | `payments` | ≥ 5 refus et ≥ 30 % de refus sur 5 min | `ALERT_PAYMENT_MIN_FAILURES` (5), `ALERT_PAYMENT_MIN_RATIO` (0.3) |
| `order_peak` | `order_peak` | `warning` | `orders` | voir ci-dessous | `ALERT_ORDER_PEAK_WINDOW_MIN` (5), `ALERT_ORDER_PEAK_BASELINE_MIN` (30), `ALERT_ORDER_PEAK_FACTOR` (3), `ALERT_ORDER_PEAK_MIN_ORDERS` (20) |
| `abandoned_cart` | `abandoned_cart` | `info` | session_id | ajout au panier sans `checkout_started`, panier ≥ 100 € | `ALERT_CART_MIN_CENTS` (10000) |
| `warehouse_saturation` | `warehouse_fill` | `warning` | warehouse_id | remplissage ≥ 90 % | `ALERT_WAREHOUSE_PCT` (90) |
| `fraud_repeated_refusals` | `fraud_detection` | `critical` | customer_id | ≥ 3 paiements refusés sur 10 min glissantes | `ALERT_FRAUD_WINDOW_MIN` (10), `ALERT_FRAUD_MAX_REFUSALS` (3) |
| `fraud_multiple_cards` | `fraud_detection` | `critical` | customer_id | ≥ 3 empreintes de carte (`card_fingerprint`) différentes sur la fenêtre | `ALERT_FRAUD_MAX_CARDS` (3) |
| `fraud_order_burst` | `fraud_detection` | `critical` | customer_id | ≥ 6 tentatives de paiement sur la fenêtre (robot) | `ALERT_FRAUD_MAX_ATTEMPTS` (6) |
| `fraud_abnormal_amount` | `fraud_detection` | `warning` | customer_id | montant ≥ 4 000 €, ou (après 3 paiements acceptés) > 5 × le panier moyen du client | `ALERT_FRAUD_AMOUNT_CEILING_CENTS` (400000), `ALERT_FRAUD_AMOUNT_FACTOR` (5) |

### Pic de commandes (`order_peak`)

1. `payment_captured` (même définition que `orders_count`) comptés par fenêtre fixe d'1 min en temps métier.
2. Un détecteur à état (série unique, dans `foreachBatch`) garde l'historique par minute (borné à 35 min) et calcule, à chaque minute :
   - `recent` = commandes payées des **5 dernières minutes** (fenêtre glissante, pas d'1 min) ;
   - `attendu` = moyenne des **30 minutes précédentes**, ramenée à 5 min (minutes sans commande = 0).
3. Alerte `warning` si `recent >= 3 × attendu` **et** `recent >= 20` (plancher contre les faux pics à faible
   trafic). Une seule alerte par pic ; réarmement quand la condition redevient fausse.
4. Pas d'alerte pendant le préchauffage (35 min d'historique nécessaires après un démarrage sans état).

Calibrage pour le trafic de démo (~0,5 commande/s, soit ~150 commandes / 5 min) : l'alerte part vers
~450 commandes / 5 min (~1,5 commande/s). Pour la déclencher, lancer un deuxième générateur de trafic à
`--rate` élevé pendant quelques minutes.

Pourquoi un job à part plutôt que dans `payment_failure_spike` (même topic) : une règle d'alerte = un job, comme les
autres ; état et checkpoint indépendants. Toutes les requêtes tournent dans le même driver : si l'une échoue, le
processus s'arrête et Docker le relance, puis chaque requête reprend depuis son checkpoint.

### Fraude par client (`fraud_*`)

Le job `fraud_detection` lit les paiements de `payments.v1` qui portent un `customer_id` (la Saga d'Orders le transmet,
avec l'empreinte de carte `card_fingerprint` fournie par la boutique) et les partitionne par client :

1. **Vitesse** (requête `fraud_velocity`) : fenêtre glissante de `ALERT_FRAUD_WINDOW_MIN` (10 min, pas d'1 min) ; l'agrégat compte tentatives,
   refus et empreintes de carte distinctes. Les règles `fraud_repeated_refusals`, `fraud_multiple_cards` et
   `fraud_order_burst` (critiques) prennent pour déclencheur le premier paiement de la rafale : les fenêtres
   glissantes successives qui contiennent la même rafale produisent le même `alert_id`, donc une seule alerte.
2. **Montant** (requête `fraud_amount`) : état par client (nombre et somme des paiements acceptés) ; `fraud_abnormal_amount` (warning) au-dessus
   du plafond, ou au-delà de 5 fois le panier moyen dès 3 paiements acceptés.

Une alerte `fraud_*` critique de moins de `FRAUD_BLOCK_MINUTES` (30 min, service Dashboard) bloque le client : la
boutique (`services/shop-service`) lit `GET /v1/fraud/customers/{id}` avant chaque paiement et refuse la commande (403).
Testé par `data/spark-streaming/tests/test_fraud_detection.py`.

### Qui consomme `watchstore.alerts.v1` ?

Produit par les six jobs d'alerte (au moins une fois), rétention 7 j.
Seul consommateur : l'ingestion du lake (`data/lakehouse/jobs/raw_ingest.py`, `alerts` dans `TOPICS`), qui l'**archive** dans la
zone raw (`raw/kafka/watchstore.alerts.v1`, jeu `raw.alerts_events` du catalogue). Le Dashboard, lui, lit les alertes
dans PostgreSQL (`analytics.alerts`, flux SSE `/v1/dashboard/alerts/stream`, état de fraude d'un client). Le topic reste
disponible pour des consommateurs futurs (notification, autres équipes), qui doivent dédoublonner par `alertId`.

## Garanties

| Sortie | Garantie | Comment |
|---|---|---|
| `kpi_windows`, `warehouse_fill` | exactement une fois en effet | upsert sur la clé naturelle ; micro-lot rejoué avec les mêmes offsets |
| `alerts` | exactement une fois en effet | identifiant déterministe et `ON CONFLICT DO NOTHING` |
| `watchstore.alerts.v1`, `*.dlq` | au moins une fois | sink Kafka de Spark non transactionnel |

Lecture en `read_committed`, offsets dans le checkpoint de chaque requête (pas dans un groupe de consommateurs Kafka),
`maxOffsetsPerTrigger` à 20 000 pour borner un rattrapage. Checkpoints dans
`s3a://watchstore-checkpoints/spark-streaming/<requête>`. Un message illisible part dans `<topic>.dlq` (requête DLQ du
topic) sans arrêter les autres requêtes.

Reprise : après un arrêt brutal du driver (`make chaos-spark`), Docker relance le conteneur ; chaque requête rejoue
le micro-lot non commité avec les mêmes offsets et l'état du lot précédent. Les écritures idempotentes donnent le même
résultat : `make check-counts` doit montrer un écart de 0.

Ingestion du lake : `data/lakehouse/jobs/raw_ingest.py` (PySpark), consommateur indépendant des topics métier.
