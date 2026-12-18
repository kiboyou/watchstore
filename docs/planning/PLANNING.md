# Planning : 2 personnes, 4 semaines

> Note : ce planning date d'avant ADR-022. Les dossiers `docker/`, `streaming/`, `infra/` correspondent aujourd'hui à `data/`, `gateway/`, `observability/`.

Du lundi 02/11/2026 au vendredi 27/11/2026. Suivi quotidien dans [`WatchStore_Planning_2_personnes.xlsx`](WatchStore_Planning_2_personnes.xlsx) (statut, avancement, charge).

## Point de départ

Le code des 7 services, des jobs Spark Structured Streaming, du lake et du front est écrit, et la configuration Docker est validée, mais **rien n'a encore tourné**. Le mois est donc organisé ainsi : faire tourner le projet (semaine 1), compléter ce qui manque pour les preuves du sujet (semaines 2 et 3), puis mesurer et préparer la soutenance (semaine 4).

## Répartition

| | Volets du sujet | Dossiers |
|---|---|---|
| **P1** | 1 (SQL et NoSQL) et 3 (API, sécurité, front) | `services/`, `libs/`, `ui/console/`, `data/databases/postgres`, `data/databases/mongo`, `tests/` |
| **P2** | 2 (lake) et 4 (temps réel), plus Docker, observabilité et logs | `docker/`, `streaming/`, `data/lakehouse/`, `infra/` (Kafka, Grafana, Prometheus, Fluent Bit...), `services/logs-service`, `tools/` |
| **Tous** | Contrats, ADR, dossier, soutenance | `contracts/`, `docs/` |

La frontière entre les deux passe par les contrats : les API et les événements Kafka. Chaque vendredi, chacun explique à l'autre ce qu'il a fait : à la soutenance, chacun doit pouvoir défendre les deux moitiés.

## Jalons (démonstration le vendredi, puis fusion de `develop` dans `main`)

| Jalon | Date | Démonstration attendue |
|---|---|---|
| **J1 · Le projet tourne** | ven. 06/11 | `make up` et `make up-stream` démarrent ; commande payée et refusée de bout en bout ; `make test-e2e` vert |
| **J2 · Le cœur est complet** | ven. 13/11 | Alerte de rupture en direct ; reprise du driver Spark sans perte ; service dégradé dans Grafana ; front complet |
| **J3 · Données et logs** | ven. 20/11 | 4 zones du lake et retour de version ; sauvegarde restaurée ; requête suivie dans les logs ; EXPLAIN mesurés |
| **J4 · Gel des fonctionnalités** | mer. 25/11 | Mercredi : plus aucune fonctionnalité, seulement corrections, mesures et documentation |
| **J5 · Prêt pour la soutenance** | ven. 27/11 | Dossier relu, démonstration chronométrée, chacun défend les deux moitiés |

Priorités : **Must** = preuve exigée par le sujet ; **Should** = utile, à faire si le Must de la semaine est fini ; **Could** = seulement s'il reste du temps. En cas de retard, on abandonne d'abord les Could, puis les Should, jamais un Must.

## Semaine 1 : Faire tourner ce qui existe (02/11 au 06/11)

| ID | Qui | Tâche | Terminée quand | Après | Priorité | Jours |
|---|---|---|---|---|---|---|
| T01 | Tous | Restaurer les fichiers cachés, protéger main et develop, `make init` et `make config` sur les deux machines | `make config` affiche « configuration valide » chez les deux | - | Must | 0.5 |
| T02 | Tous | Lire et s'approprier les 20 ADR : chacun présente à l'autre ceux de sa moitié | Chacun sait justifier chaque choix à l'oral | T01 | Must | 0.5 |
| T03 | P2 | `make up` : corriger ce qui ne démarre pas (init PostgreSQL, replica set MongoDB, Silo, Fluent Bit, Loki, Traefik) | `make ps` : tout est « healthy », les conteneurs d'initialisation sont « exited (0) » | T01 | Must | 2 |
| T04 | P1 | Services Python au vert derrière la gateway : auth (comptes de démo), orders, inventory, payments, dashboard, logs | Chaque conteneur « healthy » dans `make ps` ; connexion admin réussie par la gateway (http://localhost:8080) | T03 | Must | 1.5 |
| T05 | P1 | Catalogue PHP : installation Composer dans l'image, GraphQL qui répond, catalogue d'exemple chargé | Requête `products` renvoie les 4 montres d'exemple | T03 | Must | 1.5 |
| T06 | P1 | Parcours commande de bout en bout par la gateway : payée, refusée avec stock rendu, 401, 403, idempotence | `make test-e2e` vert | T04, T05 | Must | 1 |
| T07 | P2 | `make up-stream` : Kafka, Debezium (connecteurs enregistrés), Spark Structured Streaming démarré | Une commande créée apparaît dans watchstore.orders.v1 ; les 12 requêtes actives dans http://localhost:9108/status | T03 | Must | 2 |

Charge estimée : P1 5.0 jours, P2 5.0 jours (capacité : 5 jours chacun).

## Semaine 2 : Compléter le cœur (09/11 au 13/11)

| ID | Qui | Tâche | Terminée quand | Après | Priorité | Jours |
|---|---|---|---|---|---|---|
| T08 | P1 | Coder le changement de statut `PATCH /v1/orders/{id}/status` (machine à états) et l'afficher dans l'onglet Commandes | Transition interdite refusée en 409 ; logistics peut passer une commande en préparation | T06 | Must | 1 |
| T09 | P1 | Coder la libération des réservations expirées (tâche périodique) : la Saga reste cohérente si Commandes tombe | Réservation de plus de 15 min libérée, stock rendu, événement publié | T06 | Must | 1 |
| T10 | P1 | Front complet avec les vraies données : 5 onglets, formulaire produit, alertes en direct | Démonstration de la slide 8 du sujet (créer, modifier, relire une montre) | T05, T06 | Must | 1.5 |
| T12 | P2 | Alerte de rupture en direct et KPI du jour : corriger les jobs, tester avec `make demo-rupture` | Alerte visible dans la Vue d'ensemble sans recharger la page | T07, T10 | Must | 2 |
| T13 | P2 | Coder le taux de rupture (aujourd'hui affiché à 0 %) | Taux cohérent avec le nombre de références épuisées | T12 | Must | 1 |
| T14 | P2 | Démonstration de panne : `make chaos-spark` puis `make check-counts` | Reprise depuis le checkpoint ; écart de comptage relevé et noté | T12 | Must | 1 |
| T15 | P2 | `make up-obs` : toutes les cibles collectées, les 2 tableaux Grafana remplis, `make chaos-stock` | Service Stock arrêté : « dégradé » dans Grafana, alerte déclenchée (preuve du sujet) | T04 | Must | 1 |
| T11 | P1 | Pagination par curseur de la liste des commandes ; lecture groupée du stock dans le Catalogue | Liste de plus de 50 commandes paginée ; un seul appel au Stock par requête GraphQL | T06 | Should | 1 |

Charge estimée : P1 4.5 jours, P2 5 jours (capacité : 5 jours chacun).

## Semaine 3 : Données, lake et logs (16/11 au 20/11)

| ID | Qui | Tâche | Terminée quand | Après | Priorité | Jours |
|---|---|---|---|---|---|---|
| T16 | P1 | Ajouter l'email client et les lignes dans l'événement order_created (utilisés par le lake) | Pseudonymisation effective en zone staging ; lignes disponibles pour les ventes par marque | T06 | Must | 0.5 |
| T18 | P1 | Brancher la sauvegarde et la restauration vérifiée (conteneur ponctuel + `make backup-check`) | Restauration dans une base jetable avec comptages identiques | T03 | Must | 1 |
| T19 | P1 | Mesures EXPLAIN avant et après index, PostgreSQL et MongoDB | Plans et temps réels collés dans le dossier, avec le volume de données | T06 | Must | 0.5 |
| T21 | P2 | `make up-all` : ingestion raw, staging, curated, consumption, cron, catalogue de données, time travel | 4 zones visibles dans la console MinIO ; `make restore-lake` démontré | T07, T16 | Must | 2.5 |
| T23 | P2 | Logs : vérifier la collecte de tous les services (Python, PHP, Spark, bases), recherche, suivi par trace, vérification de l'audit | Une commande suivie dans les logs par son trace_id ; audit « intact » | T03 | Must | 1 |
| T17 | P1 | Création des partitions des mois suivants et purge des tables outbox, en tâche planifiée | Partition du mois suivant présente ; outbox vidée des événements publiés | T07 | Should | 1 |
| T20 | P1 | Envoi d'images produit vers MinIO (URL présignée en écriture) depuis le formulaire | Image affichée sur la fiche produit | T10 | Should | 1.5 |
| T22 | P2 | Ventes par marque en zone consumption (lignes de commande + dimension produits) | Table daily_sales_by_brand alimentée | T21 | Should | 1 |
| T24 | P2 | Simulateur du transporteur (topic des livraisons) | Événements de livraison continus | T07 | Could | 0.5 |

Charge estimée : P1 4.5 jours, P2 5.0 jours (capacité : 5 jours chacun).

## Semaine 4 : Finitions et soutenance (gel le mercredi) (23/11 au 27/11)

| ID | Qui | Tâche | Terminée quand | Après | Priorité | Jours |
|---|---|---|---|---|---|---|
| T26 | P1 | Tests manquants : PHPUnit du Catalogue en CI, cas d'erreur des services, CI entièrement verte | Pipeline GitHub Actions vert sur main | T06 | Must | 1 |
| T27 | P2 | Mesures des indicateurs du sujet relevées dans Grafana : latence p95 et p99, lag, reprise, fraîcheur | Colonne « Mesuré » du dossier remplie et datée | T14, T15 | Must | 1 |
| T29 | Tous | Dossier technique : mesures, journal des difficultés réelles, ce qui a été simplifié, relecture croisée | Dossier relu par les deux | T27 | Must | 1.5 |
| T30 | Tous | Support et scénario de soutenance ; deux répétitions où chacun présente la partie de l'autre | Démonstration chronométrée ; chacun répond sur l'ensemble du projet | T29 | Must | 1.5 |
| T25 | P1 | Bouton Black Friday demandé en cours (taux des anciens produits à confirmer avec l'enseignant) | Prix barrés, commande au prix remisé, 403 pour analyst | T10 | Should | 1 |
| T28 | P2 | Détection de pic de commandes | Alerte « pic de commandes » déclenchée par une rafale | T12 | Could | 1 |

Charge estimée : P1 5.0 jours, P2 5.0 jours (capacité : 5 jours chacun).

## Hors périmètre

| Élément | Pourquoi | Dans le dossier |
|---|---|---|
| Bonus Generative AI, OpenMetadata, Keycloak | Hors des exigences du sujet | Perspectives |
| Test de charge k6 et bilan Black Friday | Utile mais non exigé | Perspective |
| Alerte de force brute sur l'audit | Bonus | Perspective |

## Hypothèses

Deux personnes à temps plein (5 jours par semaine). Les charges sont des estimations, à réviser au premier vendredi : ce ne sont pas des mesures. La semaine 1 peut révéler plus de corrections que prévu au démarrage de Docker ; dans ce cas, décaler d'abord les tâches Should de la semaine 2. La date de soutenance n'est pas connue : le gel des fonctionnalités doit tomber au moins une semaine avant.

## Conventions

Une branche par tâche, nommée avec son identifiant (`feat/T08-orders-statut`) ; l'identifiant est repris dans le titre de la pull request. Voir [CONTRIBUTING.md](../../CONTRIBUTING.md) pour les commits et la définition de fini.
