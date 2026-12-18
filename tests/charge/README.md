# tests/charge : test de charge, intégrité et quotas

## 1. Présentation et rôle

Ce dossier documente le **test de charge** de la plateforme et conserve ses derniers résultats. Le test mesure :

- la performance de l'API : latences p50, p95 et p99, débit, y compris l'API Dashboard avec le compte analyst ;
- la fraîcheur des KPI temps réel pendant le trafic ;
- l'**intégrité de la base sous charge** ;
- l'application des **quotas** ;
- les **plans d'exécution** des requêtes clés.

Le script est `tools/traffic-generator/load_test.py`. Il tourne dans l'image du générateur de trafic (httpx, asyncpg), sans nouvelle dépendance.

```bash
make up-stream          # socle + Kafka + Spark Streaming (ou make up-all)
make load-test          # paliers de 20 s à 5, 10 et 20 clients simultanés
make load-test DURATION=30 LEVELS=5,10,20,40
```

Tout passe par Traefik avec le compte technique `svc-web`, comme un vrai client :

- les lectures sur le catalogue GraphQL, servi par MongoDB ;
- les écritures sur `POST /v1/orders`, ce qui déroule la Saga complète.

Les contrôles d'intégrité lisent la base avec le rôle en lecture seule `backup_ro`.

Les commandes du test utilisent la **carte de test 0000**. La Saga s'exécute alors entièrement :

1. réservation du stock ;
2. paiement refusé ;
3. compensation (le stock est rendu) ;
4. événements dans l'outbox.

Le test se rejoue donc sans vider le stock de la démonstration. Ses commandes restent visibles dans la console au statut `payment_failed`, avec une clé d'idempotence `load-<run>-…`.

## 2. Résultats (17/12/2026)

**Environnement.**

- **Machine :** Docker Desktop sur un poste portable, machine virtuelle de 9,7 Go de RAM et 8 processeurs virtuels, une instance de chaque service, profils `stream` et `obs`.
- **Paliers :** 30 s chacun.
- **Quota Traefik :** 50 requêtes par seconde en moyenne, pointe 100 (`gateway/traefik/dynamic.yml`).

### 2.1 Lectures : catalogue GraphQL (PHP + MongoDB)

| Clients simultanés | Réponses | Débit (req/s) | p50 (ms) | p95 (ms) | p99 (ms) | Erreurs 5xx |
|---|---|---|---|---|---|---|
| 5 | 1 391 | 46,4 | 95 | 189 | 256 | 0 % |
| 10 | 1 434 | 47,8 | 194 | 357 | 487 | 0 % |
| 20 | 1 572 | 52,4 | 362 | 653 | 827 | 0 % |

### 2.2 Lectures : API Dashboard, compte analyst (`summary`, `orders-hourly`, `alerts`)

| Clients simultanés | Réponses | Débit (req/s) | p50 (ms) | p95 (ms) | p99 (ms) | Erreurs 5xx | 429 rejoués |
|---|---|---|---|---|---|---|---|
| 5 | 1 586 | 52,9 | 21 | 70 | 132 | 0 % | 106 |
| 10 | 1 531 | 51,0 | 23 | 81 | 131 | 0 % | 254 |
| 20 | 1 560 | 52,0 | 22 | 100 | 164 | 0 % | 556 |

### 2.3 Écritures : `POST /v1/orders`, Saga complète avec compensation

| Clients simultanés | Réponses | Débit (req/s) | p50 (ms) | p95 (ms) | p99 (ms) | Erreurs 5xx |
|---|---|---|---|---|---|---|
| 5 | 345 | 11,5 | 405 | 792 | 955 | 0 % |
| 10 | 282 | 9,4 | 1 019 | 1 823 | 2 311 | 0 % |
| 20 | 267 | 8,9 | 2 124 | 3 423 | 3 696 | 0 % |

**Fraîcheur des KPI pendant les écritures.** Le premier recalcul arrive 9 s après les premières commandes. Ensuite, sur 83 mesures (une par seconde), l'âge du dernier calcul est de 3 s en médiane, 9 s au p95 et 13 s au maximum. La cible du rôle analyst est de moins de 60 s.

### 2.4 Intégrité de la base après la charge

| Contrôle | Attendu | Mesuré |
|---|---|---|
| Sagas terminées (402) retrouvées en base au statut `payment_failed` | 894 | 894 |
| Clé d'idempotence sans commande (orpheline) | 0 | 0 |
| Commandes sans ligne | 0 | 0 |
| 10 envois simultanés de la même `Idempotency-Key` | 1 commande | 1 (un 402, neuf 409 `IDEMPOTENCY_IN_PROGRESS`) |
| Stocks négatifs, ou réservé supérieur au stock | 0 | 0 |
| Lignes de stock modifiées après compensation (tout rendu) | 0 | 0 sur 74 |

### 2.5 Quotas

Une rafale de 1 000 requêtes sans jeton est envoyée par 4 clients en 9,5 s, soit 105 requêtes par seconde demandées :

- **850 réponses 429 :** Traefik les refuse avant d'atteindre les services ;
- **150 réponses 401 :** requêtes admises, puis refusées faute de jeton.

Un client authentifié qui reçoit un 429 lit `Retry-After` et rejoue. C'est ce que font le générateur de trafic et ce test (colonne « 429 rejoués » de la partie 2.2).

### 2.6 Plans d'exécution (`EXPLAIN (ANALYZE, BUFFERS)`, après la charge)

| Requête | Index utilisé | Partitions lues | Durée (ms) |
|---|---|---|---|
| Commandes d'un client (onglet Commandes) | `(customer_id, created_at DESC)` | 18 / 18, un parcours d'index par partition | 1,2 |
| Commandes par statut (console) | `(status, created_at DESC)` | 18 / 18, un parcours d'index par partition | 1,0 |
| Commandes du mois | aucun (agrégat) | **5 / 18** (élagage des partitions par `created_at`) | 12,9 |
| Paiements d'une commande | `idx_pay_order` | sans objet | 0,2 |
| Dernières alertes temps réel | `idx_alerts_recent` | sans objet | 0,1 |

## 3. Lecture des résultats

- **Aucune erreur 5xx et aucune incohérence**, même au palier le plus haut. Sous concurrence :
  - les contraintes `CHECK` (`reserved <= on_hand`), le verrou optimiste du stock et la clé d'idempotence tiennent ;
  - la compensation de la Saga rend exactement le stock réservé.
- **API Dashboard (cible analyst : p95 < 500 ms) :** p95 de 70 à 100 ms, très en dessous de la cible. Elle lit des KPI déjà calculés par Spark. Son débit est plafonné par le quota de 50 requêtes par seconde (429 rejoués), pas par le service.
- **Catalogue :** la cible p95 < 500 ms est tenue jusqu'à 10 clients simultanés ; à 20 clients, le débit atteint le quota (environ 50 requêtes par seconde).
- **Écritures :** environ 10 commandes par seconde, soit à peu près 600 par minute. Chaque commande enchaîne 4 appels : catalogue, réservation, paiement, mise à jour.
- **Au-delà de la capacité, le débit plafonne et la latence monte en proportion du nombre de clients** (loi de Little : 20 clients divisés par 8,9 commandes/s donnent environ 2,2 s, le p50 mesuré est de 2,1 s). Le système ralentit sans erreur ; il ne s'effondre pas. Pour aller au-delà, on ajoute des répliques : les services sont sans état (sessions dans le JWT, état partagé dans Redis), ce qui permet le passage à l'échelle horizontal derrière Traefik.
- **Le quota (50 requêtes par seconde par adresse IP) protège les services** d'un client trop gourmand ; un usage normal (la console, la boutique) en reste loin.
- **Les index composites servent bien les écrans :**
  - lecture des 20 premières lignes déjà triées, sans tri en mémoire (nœud `Limit` sur un parcours d'index) ;
  - le partitionnement mensuel limite la requête du mois à 5 partitions sur 18 (le mois courant, les mois futurs pré-créés et la partition par défaut).

## 4. Exactly-once après une panne

`make chaos-spark` (kill -9 du driver) pendant `make demo`, puis `make check-counts` au repos :
3 109 `payment_captured` dans Kafka et 3 109 commandes comptées par Spark, soit un **écart de 0**. Pendant le trafic,
l'écart est de quelques unités : ce sont les derniers paiements, pas encore traités par un micro-lot.

## 5. Délai entre une panne et son alerte (cible admin : moins de 10 s)

`make alert-delay` (script `tools/chaos/alert_delay.sh`) provoque la panne d'un service. Il chronomètre ensuite, en interrogeant Prometheus toutes les 0,5 s :

- le passage au statut **dégradé** (onglet Observabilité, `GET /v1/platform/health`) ;
- le déclenchement de l'**alerte `ServiceDown`**.

Deux pannes sont testées :

- **arrêt** du conteneur (`stop`) ;
- **gel** du processus (`pause`), comme un service bloqué qui ne répond plus.

| Service | Panne | Statut dégradé | Alerte `ServiceDown` |
|---|---|---|---|
| payments | arrêt | 1,5 s | 6,2 s |
| payments | gel | 2,9 s | 7,6 s |
| inventory | arrêt | 1,6 s | 6,9 s |
| inventory | gel | 3,1 s | 8,4 s |
| catalog | arrêt | 1,4 s | 6,1 s |
| catalog | gel | 2,9 s | 7,6 s |

**La cible est tenue dans les six cas (6 à 8,4 s).**

Avant cette mesure, deux défauts passaient inaperçus :

1. **Un conteneur arrêté ne déclenchait aucune alerte.** Sa cible disparaissait de la découverte Docker, il n'y avait donc plus de série `up == 0`. Il disparaissait aussi de l'onglet Observabilité au lieu d'apparaître en dégradé.
2. **Un service gelé n'était signalé qu'au bout de 23 s.** Cela venait de la collecte toutes les 5 s, de l'évaluation toutes les 5 s et de la condition `for: 10s`.

Correctifs :

- `ServiceDown` couvre aussi les services vus dans la dernière heure et absents maintenant ;
- le service Dashboard les affiche en dégradé ;
- les services sont collectés toutes les 2 s, avec un délai d'attente de 1 s (`observability/prometheus/prometheus.yml`) ;
- la règle est évaluée toutes les 2 s avec `for: 4s` (`observability/prometheus/rules.yml`).

La condition `for: 4s` demande que la panne dure au moins 4 s, soit plusieurs collectes en échec de suite : un seul échec isolé ne déclenche pas d'alerte.

## 6. Délais de bout en bout : logistique et catalogue

`make latency-check` (script `tools/traffic-generator/latency_check.py`, 30 essais par mesure) :

- **Logistique.** Une réception d'une unité de stock passe par PostgreSQL, l'outbox, Debezium, Kafka, Spark (`warehouse_fill`), `analytics.warehouse_fill` et l'API Dashboard. Le script mesure le délai jusqu'à l'API (chaîne de traitement seule) et jusqu'à l'écran. Pour l'écran, un second observateur relit le taux comme la console, chaque seconde, à un instant quelconque.
- **Catalogue.** Un changement de prix fait par `catalog_manager` (mutation GraphQL `updateProduct`) est mesuré jusqu'au prix affiché par la boutique. Le prix d'origine est remis après chaque essai.

| Mesure | Médiane | p95 | Max | Cible |
|---|---|---|---|---|
| Réception de stock jusqu'à l'API Logistique | 3,0 s | 3,3 s | 3,3 s | |
| Réception de stock jusqu'à l'onglet Logistique | 3,4 s | **4,1 s** | 4,2 s | p95 < 5 s |
| Changement de prix jusqu'à la boutique | 0,1 s | **0,1 s** | 0,1 s | < 60 s |

**Le prix est pris en compte immédiatement.** La boutique lit le catalogue à chaque requête, sans cache.

**La logistique ne tenait pas sa cible au départ :** 9 s en médiane et 11,2 s au p95 jusqu'à l'API, plus jusqu'à 10 s d'attente du rafraîchissement de la console. Deux réglages ont corrigé cela :

- **Spark :** le déclencheur de `warehouse_fill` passe de 10 s à 1 s (`data/spark-streaming/jobs/warehouse_fill.py`). Le topic `inventory` est peu volumineux : un micro-lot vide coûte environ 8 ms, un micro-lot avec données environ 1,7 s. Le driver reste à environ 4 % de CPU au repos.
- **Console :** l'onglet Logistique relit le taux de remplissage chaque seconde (`ui/console/src/pages/Logistics.tsx`). C'est une requête légère, très en dessous du quota. Les listes de commandes restent rafraîchies toutes les 10 s.
