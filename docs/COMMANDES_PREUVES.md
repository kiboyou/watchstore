# Commandes des preuves mesurées

Cette page donne, pour chaque preuve citée en soutenance, la commande qui la rejoue et le résultat attendu.
Toutes les commandes se lancent depuis la racine du dépôt. Si les ports 8080 ou 27018 sont déjà pris sur la
machine, ajoutez à chaque commande `GATEWAY_PORT=8088 MONGO_PORT=27028` (exemple : `make load-test GATEWAY_PORT=8088 MONGO_PORT=27028`).

## 0. Démarrage

| Commande | Effet |
|---|---|
| `make init` | crée `.env` et les clés JWT si absents |
| `make up-all` ou `make up-obs` puis `make up-lake` | socle, streaming, observabilité, lake |
| `make urls` | adresses de l'application, de Grafana, Swagger, MinIO, Spark UI |
| `make ps` | état des conteneurs |
| `make demo` | trafic simulé continu (Ctrl+C pour arrêter), utile pour remplir Grafana |

## 1. Charge (C1.1, C1.4, C2.1)

| Commande | Ce qui est mesuré | Résultat attendu |
|---|---|---|
| `make load-test` | latences p50, p95 et p99 par palier, erreurs 5xx, intégrité (stock avant et après, Sagas), quota, EXPLAIN | 0 erreur 5xx ; API Dashboard p95 de 70 à 100 ms ; environ 50 lectures/s et 10 commandes/s ; quota : environ 850 réponses 429 sur 1 000 |
| `make load-test LEVELS=5,20 DURATION=20` | même test, paliers et durée choisis | |

Résultats détaillés : [tests/charge/README.md](../tests/charge/README.md).

## 2. Résilience et délais (C1.3, C1.4, C2.4)

| Commande | Ce qui est mesuré | Résultat attendu |
|---|---|---|
| `make alert-delay s=payments m=stop` | délai entre l'arrêt d'un conteneur et l'alerte ServiceDown | 6 à 8,4 s (cible < 10 s) |
| `make alert-delay s=payments m=pause` | même mesure pour un service gelé | |
| `make chaos-stock` | service Stock arrêté 60 s : circuit breaker ouvert, statut dégradé | onglet Observabilité et Grafana passent à « dégradé », puis reviennent |
| `make demo` (terminal 1) puis `make chaos-spark` (terminal 2) ; arrêter `make demo` (Ctrl+C), attendre 30 s, puis `make check-counts` | arrêt brutal de Spark Streaming sous trafic, reprise depuis les checkpoints | écart nul entre Kafka et Spark (exactly-once) |
| `make latency-check` | mouvement de stock vers l'onglet Logistique ; nouveau prix vers la boutique | Logistique p95 < 5 s (mesuré 4,1 s) ; prix < 1 min (mesuré 0,1 s) |
| `make demo-rupture` | rafale de ventes sur une série limitée | alerte de stock bas à l'écran sans recharger |
| `make demo-refus` | paiements refusés (carte 0000) | Saga compensée, stock rendu |

## 3. Qualité, transformation et rétention du lake (C2.3, C2.4)

Le profil lake doit tourner (`make up-lake`). `--date` est le jour d'**ingestion** dans la zone raw (partition
`ingest_date`) : le jour même si le lake vient d'être lancé, la veille pour le cron de nuit. Une date sans
ingestion donne `read: 0`.

```bash
make lake-job j="extract_reference.py"
for e in orders inventory payments shipments; do make lake-job j="staging.py $e --date $(date +%F)"; done
make lake-job j="curated.py --date $(date +%F)"
make lake-job j="consumption.py --date $(date +%F)"
make quality-report DAYS=7
```

| Commande | Ce qui est montré |
|---|---|
| `staging.py` | typage, dédoublonnage, pseudonymisation ; lignes invalides envoyées en quarantaine (règles de `data/lakehouse/conf/quality_rules.yaml`) |
| `curated.py`, `consumption.py` | modèle en étoile (faits et dimensions), tables prêtes pour le Dashboard |
| `make quality-report DAYS=7` | rapport de qualité : lignes lues, valides, rejetées, règles non bloquantes signalées |
| `make restore-lake` | historique Delta (5 dernières versions) de `curated/fact_stock_snapshots` |
| `make restore-lake VERSION=n` | lecture de la version n puis RESTORE (time travel) |
| `make lake-job j="maintenance.py"` | OPTIMIZE puis VACUUM 168 h : rétention de 7 jours des anciens fichiers Delta |

Autres rétentions : Kafka par topic ([data/kafka/topics/topics.txt](../data/kafka/topics/topics.txt)), Loki 7 jours
(`LOKI_RETENTION=168h`), partitions mensuelles PostgreSQL.

## 4. Sauvegarde, sécurité et tests

| Commande | Ce qui est montré |
|---|---|
| `make backup-check` | sauvegarde PostgreSQL et MongoDB vers MinIO, restauration dans une base jetable, comptages identiques |
| `make test` | tests unitaires Python et contrats |
| `make test-e2e` | parcours de bout en bout : 401, 403, Saga, idempotence |
| `GET /v1/audit/verify` (compte admin) | chaîne de hachage du journal d'audit : `{"valid": true}` |
| `SET ROLE svc_logs; DELETE FROM audit.events;` (psql) | refusé : le journal d'audit est en ajout seul |
