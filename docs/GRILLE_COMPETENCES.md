# Grille des compétences RNCP40875, bloc 1 : où trouver les preuves

Ce document prend, une par une, les 30 lignes de la grille d'évaluation du bloc 1 (compétences C1.1 à C2.4). Pour chacune, il donne la preuve dans le dépôt et la commande qui la démontre.

- Les chemins sont relatifs à la racine du dépôt.
- Les commandes `make` se lancent après `make up-all`, sauf indication contraire.
- Le dossier technique, remis à part, reprend les mêmes preuves en les argumentant.

## C1.1 Base de données relationnelle

| Critère | Preuves | Démonstration |
|---|---|---|
| Le modèle relationnel répond au besoin du client et de la gouvernance | Un schéma par domaine métier : `data/databases/postgres/sql/01_orders.sql` (clients, commandes, lignes, historique des statuts), `02_inventory.sql` (entrepôts, stock, réservations, mouvements), `03_payments.sql`, `04_auth.sql` (utilisateurs, rôles, RBAC). Le schéma est dessiné dans `docs/diagrams/pg_schema.png`, justifié par ADR-001 et ADR-003 | Onglets Commandes et Logistique de la console, pgAdmin (port 5050) |
| Les technologies et langages de requête sont appropriés | PostgreSQL 16 pour le transactionnel (ADR-001, avec MongoDB et Cassandra comparés), SQL paramétré dans les dépôts (`services/*/app/repositories/`), un rôle `svc_<service>` par service (`data/databases/postgres/init/00_roles_and_schemas.sh`) | `make test` |
| Normalisation et intégrité | Tables en 3e forme normale (relation N-N `user_roles`) ; clés étrangères, `CHECK` (`reserved <= on_hand`, quantités, format des e-mails), `UNIQUE`, colonnes générées (`line_total_cents`) ; verrou optimiste sur le stock (`version`) ; idempotence (`orders.idempotency_keys`) ; outbox écrite dans la même transaction | `tests/charge/README.md`, partie 2.4 |
| Tests de charge confirmant l'intégrité et la performance | `tools/traffic-generator/load_test.py` mesure les latences p50, p95 et p99 sur 3 paliers, puis contrôle l'intégrité (0 orpheline, 0 stock incohérent, stock rendu à l'identique, idempotence sous concurrence) et lance `EXPLAIN ANALYZE`. Les résultats commentés sont dans `tests/charge/README.md` ; le partitionnement mensuel est décrit dans ADR-004 | `make load-test` |

## C1.2 Base de données non relationnelle

| Critère | Preuves | Démonstration |
|---|---|---|
| Le choix NoSQL est justifié par les types de données et les besoins analytiques | ADR-002 compare MongoDB, PostgreSQL JSONB et Cassandra. Les attributs d'une montre varient selon la catégorie (automatique, quartz, connectée, bracelet) ; le catalogue est surtout lu et cherché en texte libre. Redis sert pour l'état éphémère (compteurs, disjoncteur, cache), MinIO pour les objets | Mongo Express (port 8081) |
| Gestion efficace des données semi-structurées et non structurées | **Semi-structurées :** `data/databases/mongo/init/01_catalog_collection.js`, avec un validateur `$jsonSchema` sur le tronc commun, un sous-document `attributes` libre et un index texte pondéré en français. **Non structurées :** les descriptions en texte libre ; les images dans le bucket MinIO `watchstore-media` (référencées par `images[].object_key`) ; les logs bruts dans Loki ; les passages de texte de l'assistant RAG, indexés en vecteurs (pgvector) et en plein texte (`tsvector`) dans `data/databases/postgres/migrations/2026-12-04_assistant.sql` | Recherche dans la boutique (port 8090) ; `make up-assistant` puis une question à l'assistant ; logs dans Grafana Explore |
| L'architecture répond à l'intégration de données multivariées | Le lake réunit PostgreSQL (CDC Debezium), MongoDB (change stream), le clickstream et les fichiers de référence. Tout porte une enveloppe d'événement commune (`contracts/events/event_envelope.schema.json`) et le catalogue de données est dans `data/lakehouse/conf/catalog.yaml` | Console MinIO (port 9001), bucket `watchstore-lake` |

## C1.3 Data lake

| Critère | Preuves | Démonstration |
|---|---|---|
| Les indicateurs de performance (latence, capacité, vitesse) sont définis et suivis | Les cibles par rôle sont dans le tableau de bord Grafana `observability/grafana/dashboards/indicateurs-par-role.json` : lag Kafka < 1 000, erreurs < 1 %, fraîcheur des KPI < 60 s, API p95 < 500 ms, panne vers alerte < 10 s, reprise < 30 s, durée des micro-lots. Mesures : API Dashboard p95 70 à 100 ms, fraîcheur des KPI 9 s au p95, panne vers alerte 6 à 8,4 s, stock vers onglet Logistique 4,1 s au p95 (cible < 5 s), prix vers boutique 0,1 s (cible < 1 min) (`tests/charge/README.md`). Les alertes sont dans `observability/prometheus/rules.yml` (dont `BatchJobNotSucceeded` pour les jobs du lake). La page `/status` de Spark (port 9108) donne le débit par requête | Grafana (port 3001), `make load-test`, `make alert-delay`, `make latency-check` |
| Sécurité et protection des données, en concertation avec la gouvernance | **Pseudonymisation :** dès la zone staging, `customer_id` est remplacé par un HMAC-SHA256 (`docs/lake/zones.md`, `data/lakehouse/jobs/staging.py`), et le catalogue indique si une table contient des données personnelles (`catalog.yaml`, champ `pii`). **Accès et secrets :** les rôles en lecture seule (`backup_ro`) ; les secrets générés hors du dépôt (`make init`, gitleaks en pre-commit) ; la sécurité globale décrite dans `docs/security/README.md` et `docs/security/rbac_matrix.md`. **Traçabilité et rétention :** l'audit chaîné (ADR-020), la rétention (VACUUM 7 jours) et le time travel (`make restore-lake`) | `make quality-report`, `make restore-lake VERSION=…` |
| Haute disponibilité et continuité des opérations, concertées avec l'architecte d'infrastructures | Statut « dégradé » défini avec l'exploitation (ADR-015) ; disjoncteur et Saga avec compensation (ADR-012) ; replica set MongoDB `rs0` ; sauvegarde et restauration vérifiées par comptage (`tools/backup/backup_restore.sh`) ; checkpoints Spark dans MinIO ; buckets versionnés | `make backup-check`, `make chaos-stock` |

## C1.4 Infrastructures scalables et résilientes

| Critère | Preuves | Démonstration |
|---|---|---|
| L'architecture répond aux besoins de scalabilité | Services sans état derrière Traefik (sessions dans le JWT, état partagé dans Redis) ; topics Kafka partitionnés par clé (`data/kafka/topics/topics.txt`) ; commandes partitionnées par mois (ADR-004) ; lake en Delta partitionné par `process_date`. La capacité mesurée et le seuil à partir duquel ajouter des répliques sont dans `tests/charge/README.md`, partie 3 | `make load-test` |
| La résilience aux pannes est prise en compte et testée | Disjoncteur (métrique `circuit_breaker_state`), délais d'attente, Saga et compensation (ADR-012) ; exactly-once en effet (ADR-009, écart 0 après un kill -9 pendant le trafic) ; alerte en 6 à 8,4 s après une panne ; scripts de chaos dans `tools/chaos/` | `make chaos-stock`, `make chaos-spark` puis `make check-counts`, `make alert-delay`, `make demo-refus` |

## C2.1 API

| Critère | Preuves | Démonstration |
|---|---|---|
| Les technologies de l'API sont appropriées | REST en FastAPI (Python) pour le transactionnel, GraphQL en PHP pour le catalogue (ADR-016), Traefik comme passerelle (ADR-011, avec Kong et NGINX comparés). Les contrats sont écrits d'abord : `contracts/openapi/*.v1.yaml` et `contracts/graphql/`, validés en CI | Swagger UI (port 8083) |
| L'architecture déployée rend les données accessibles | Une adresse unique (`/v1/...`) via Traefik ; Server-Sent Events pour le direct ; tables de consommation du lake ; console et boutique | Console (port 8080), boutique (port 8090) |
| La complexité de l'API est adaptée aux données | GraphQL pour un catalogue aux attributs variables (le client choisit ses champs) ; REST, idempotence et pagination par curseur pour les commandes ; codes d'erreur métier normalisés (`INSUFFICIENT_STOCK`, `IDEMPOTENCY_KEY_REUSED`…) | `tests/e2e/test_parcours.py` |
| Les mécanismes d'authentification sont déployés | JWT RS256 émis par le service Auth et vérifié par Traefik ForwardAuth (ADR-013) ; comptes techniques par clé d'API ; tentatives de connexion limitées dans Redis | `make test-e2e` (401 sans jeton, 401 avec un faux jeton) |
| Les autorisations et les quotas sont faciles à comprendre et à intégrer | La matrice des droits par rôle est sur une page (`docs/security/rbac_matrix.md`), et chaque route déclare son rôle et son scope. Le quota de Traefik (50 req/s, pointe 100) est dans `gateway/traefik/dynamic.yml` ; il répond 429 avec `Retry-After`, mesuré dans `tests/charge/README.md`, partie 2.5 | `make test-e2e` (403), `make load-test` (429) |

## C2.2 Streaming

| Critère | Preuves | Démonstration |
|---|---|---|
| Une veille technologique identifie les solutions de streaming adaptées | `docs/VEILLE_TECHNOLOGIQUE.md` (critères, comparaisons, pistes surveillées), plus ADR-007 (Kappa contre Lambda), ADR-018 (Debezium) et ADR-021 (moteur de flux) | |
| Traitement en micro-lots et analyse des données d'une période (secondes) | `data/spark-streaming/`, 7 jobs et 12 requêtes avec un déclencheur toutes les 5 à 10 s. Fenêtres d'une minute pour les KPI, fenêtre glissante de 5 minutes pour les refus de paiement et de 10 minutes pour la fraude, fenêtre de session de 30 minutes pour les paniers (`docs/streaming/jobs.md`) | Spark UI (port 4040), `/status` (port 9108), onglet Vue d'ensemble pendant `make demo` |
| Traitement en temps réel, au fil de l'eau | Consommateur Kafka du service Logs (audit, message par message), Server-Sent Events de l'API Dashboard vers la console, ingestion continue dans le lake (`data/lakehouse/jobs/raw_ingest.py`) | `make demo-rupture` : l'alerte s'affiche et sonne dans la console |
| L'implémentation est faite avec les équipes métier et techniques | Les besoins viennent des rôles métier (un tableau de bord et un onglet par rôle, cibles validées par rôle dans `indicateurs-par-role.json`). Le travail est organisé dans `docs/planning/PLANNING.md` (répartition, démonstration chaque vendredi). Les décisions sont prises en ADR, relues en pull request (`CONTRIBUTING.md`) et vérifiées par la CI (`.github/workflows/`) | Historique des pull requests |

## C2.3 Transformation des données

| Critère | Preuves | Démonstration |
|---|---|---|
| Les outils d'intégration transforment et formatent les données selon les besoins métier | PySpark et Delta (ADR-008). Le passage par zones raw, staging, curated puis consumption est décrit dans `docs/lake/zones.md` : typage, dédoublonnage sur `event_id`, pseudonymisation, tables métier | `make lake-job j="staging.py orders --date …"` |
| L'intégration de sources variées est fluide et cohérente | Une enveloppe d'événement unique pour toutes les sources ; Debezium pour PostgreSQL et MongoDB ; les fichiers de référence passent par `extract_reference.py` | `docs/FLUX.md` |
| Les données sont structurées pour l'analyse multidimensionnelle à grande échelle | Modèle en étoile dans `curated` : faits (`fact_orders`, `fact_order_lines`, `fact_stock_snapshots`, `fact_shipments`) et dimensions (`dim_date`, `dim_products`, `dim_warehouses`) déclarés dans `catalog.yaml`. Tables de consommation agrégées, partitionnement par date | Tables dans MinIO, `docs/lake/README.md` |
| L'intégration et la mise en scène atteignent les objectifs de performance | Zone staging partitionnée ; compaction OPTIMIZE et VACUUM la nuit (`maintenance.py`) ; MERGE incrémental ; jobs planifiés en dehors des heures de trafic (`data/cron/ofelia.ini`, ADR-014) | `make lake-job j="maintenance.py"` |

## C2.4 Optimisation des pipelines

| Critère | Preuves | Démonstration |
|---|---|---|
| Les pipelines intègrent des données de sources différentes | CDC PostgreSQL, change stream MongoDB, clickstream, fichiers de référence, tous dans Kafka puis dans le lake | Onglet Flux et orchestration de la console |
| Les pipelines donnent un accès rapide aux données | KPI recalculés toutes les 10 s et lus par index (`idx_kpi_metric`) ; alertes poussées en SSE ; API Dashboard p95 de 70 à 100 ms et plans d'exécution de 0,1 à 13 ms (`tests/charge/README.md`, parties 2.2 et 2.6) | Onglet Vue d'ensemble, `make load-test` |
| Les indicateurs mesurent la performance du transfert de données | Débit en messages par seconde et lag par groupe Kafka (kafka-exporter), durée des micro-lots et fraîcheur des KPI, débit par requête Spark (`/status`), écart de comptage Kafka contre Spark | Grafana, `make check-counts` |
| La qualité des données garantit des analyses exploitables | Règles bloquantes et non bloquantes dans `data/lakehouse/conf/quality_rules.yaml` ; les lignes rejetées vont en quarantaine ; le rapport qualité conservé est dans `consumption/quality_report` (`quality_report.py`) ; des tests unitaires couvrent les règles (`data/lakehouse/tests/test_quality.py`) ; les messages invalides du flux vont en lettres mortes (`dead_letters`) | `make quality-report DAYS=7` |

## Où se trouve quoi (résumé)

| Thème | Dossier |
|---|---|
| Décisions d'architecture (22 ADR) | `docs/adr/` |
| Veille technologique | `docs/VEILLE_TECHNOLOGIQUE.md` |
| Schémas d'architecture | `docs/diagrams/` |
| Bases relationnelles et NoSQL | `data/databases/` (postgres, mongo, minio) |
| Streaming | `data/kafka/`, `data/spark-streaming/`, `docs/streaming/` |
| Lake, qualité, catalogue de données | `data/lakehouse/`, `docs/lake/` |
| API et contrats | `services/`, `contracts/`, `gateway/` |
| Sécurité | `docs/security/`, `services/auth-service/` |
| Observabilité et indicateurs | `observability/` |
| Tests (bout en bout, charge) | `tests/`, plus les dossiers `tests/` de chaque module |
| Résilience (chaos, sauvegarde) | `tools/chaos/`, `tools/backup/` |
| Utilisation de la plateforme | `docs/GUIDE_UTILISATION.md` |
| Organisation de l'équipe | `docs/planning/` |
