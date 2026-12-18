# Veille technologique : streaming et traitement des données

Ce document rassemble la veille menée avant de choisir les briques de streaming et de traitement de WatchStore.

- **Ce qu'il apporte :** il présente les critères, les solutions étudiées et le choix retenu pour chaque besoin.
- **Où sont les détails :** chaque choix est ensuite tracé dans une ADR (`docs/adr/`), avec ses options et ses conséquences.
- **Comment il se maintient :** il est relu à chaque montée de version (les versions sont fixées dans `.env.example`).

## 1. Méthode

Les besoins viennent du sujet et des équipes métier (rôles de la console : admin, analyst, logistics, catalog_manager, service_account) :

- les **indicateurs à jour en quelques secondes** (chiffre d'affaires, commandes, taux de rupture) ;
- les **alertes au fil de l'eau** : rupture de stock, pic de refus de paiement, panier abandonné, entrepôt plein, fraude par client ;
- un **historique** exploitable pour l'analyse (lake) ;
- **aucune perte ni aucun doublon** dans les chiffres, même après une panne.

Chaque solution est notée sur les mêmes critères :

| Critère | Pourquoi il compte ici |
|---|---|
| Garanties de livraison (au moins une fois, exactement une fois) | Les KPI financiers ne tolèrent ni perte ni doublon (ADR-009) |
| Latence obtenue | Secondes pour les KPI, quasi immédiat pour l'audit et les alertes poussées au front |
| Rejeu et reprise après panne | Recalcul par relecture (Kappa, ADR-007), reprise depuis un checkpoint |
| Empreinte mémoire et démarrage | La plateforme entière doit tenir sur un poste de développement |
| Langage et écosystème | Python dans les services et le lake : un seul langage pour l'équipe data |
| Maturité, communauté, licence | Solutions open source, documentées et maintenues |

## 2. Transport des événements

| Solution | Points forts | Limites pour WatchStore | Verdict |
|---|---|---|---|
| **Apache Kafka (KRaft)** | Journal persistant et rejouable, partitions ordonnées par clé, transactions, connecteurs Kafka Connect (Debezium), standard du marché | Plus gourmand qu'un simple broker de messages | **Retenu** (version 3.8, mode KRaft sans ZooKeeper) |
| RabbitMQ | Simple, routage riche, faible latence | File consommée puis supprimée : pas de rejeu, donc ni recalcul Kappa ni reprise depuis un offset | Écarté |
| Apache Pulsar | Stockage séparé (BookKeeper), multi-tenant | Trois composants à faire tourner, écosystème Python et Spark moins fourni | Écarté (trop lourd) |
| Redpanda | Compatible avec le protocole Kafka, binaire unique et léger | Licence source-available, connecteurs Kafka Connect à ajouter à part | Surveillé : alternative possible sans changer le code |

## 3. Capture des changements (publier les faits métier)

| Solution | Points forts | Limites | Verdict |
|---|---|---|---|
| Écriture directe dans Kafka par chaque service | Simple | Double écriture non atomique (base et Kafka) | Écarté |
| Outbox et relais par interrogation | Atomique | Relais à écrire, latence liée à la fréquence d'interrogation | Écarté |
| **Outbox et Debezium** (WAL PostgreSQL, change stream MongoDB) | Atomique, lit le journal de la base, aucun code Kafka dans les services | Un composant de plus (Kafka Connect) | **Retenu** (ADR-018, Debezium 2.7) |

## 4. Moteur de traitement en flux

| Solution | Points forts | Limites | Verdict |
|---|---|---|---|
| **Spark Structured Streaming (PySpark)** | Même moteur que le lake (un seul savoir-faire, une seule image) ; fenêtres sur le temps métier et watermark ; checkpoints ; `foreachBatch` pour des sorties idempotentes | Micro-lots, donc une latence de quelques secondes | **Retenu** (ADR-021, Spark 3.5.2) |
| Spark Structured Streaming (Scala) | API la plus complète | Langage absent du reste du dépôt | Écarté |
| Kafka Streams | Léger, embarqué dans une application | Java uniquement, aucune écriture dans le lake | Écarté |
| Consommateur Kafka applicatif (Python) | Traitement message par message, latence minimale | Pas de fenêtres ni d'état géré : à réserver aux traitements simples | **Retenu en complément** pour l'audit (service Logs) |

## 5. Deux modes de traitement dans la plateforme

| Mode | Où | Latence | Exemple |
|---|---|---|---|
| **Micro-lots** : traiter l'ensemble des données d'une période | `data/spark-streaming/`, 7 jobs et 12 requêtes, déclencheur toutes les 5 à 10 s | Quelques secondes | Chiffre d'affaires par fenêtre d'une minute, taux de rupture, fraude sur une fenêtre glissante de 10 min |
| **Au fil de l'eau** : traiter chaque événement dès qu'il arrive | Consommateur Kafka du service Logs (`watchstore.audit.v1`), Server-Sent Events de l'API Dashboard vers la console | Inférieure à la seconde | Une connexion refusée apparaît dans l'audit, une alerte s'affiche et sonne dans la console sans rafraîchir |

Le lake reçoit aussi le flux en continu (`raw_ingest`, Spark Structured Streaming vers Delta). Les traitements lourds de la nuit (staging, curated, consumption) sont ensuite lancés par le cron (ADR-014).

## 6. Format de table du lake

| Solution | Points forts | Limites | Verdict |
|---|---|---|---|
| **Delta Lake** | Transactions ACID, time travel, MERGE, intégration native avec Spark | Écosystème centré sur Spark | **Retenu** (ADR-005, delta-spark 3.2.0) |
| Apache Iceberg | Multi-moteurs, évolution du partitionnement | Demande un catalogue en plus (REST, Hive ou Nessie) | Surveillé : candidat si un second moteur de requête arrive |
| Apache Hudi | Upserts incrémentaux | Configuration plus complexe, communauté plus réduite | Écarté |
| Parquet seul | Simple | Ni transaction ni historique | Écarté |

## 7. Garanties de bout en bout

Le choix « exactement une fois en effet » (ADR-009) s'appuie sur trois éléments :

1. **une source rejouable :** Kafka, lu en `read_committed` ;
2. **un checkpoint :** stocké dans MinIO ;
3. **des sorties idempotentes :** upsert par clé déterministe dans PostgreSQL, et MERGE Delta dans le lake.

La preuve se lance avec `make chaos-spark`, puis `make check-counts`.

## 8. Pistes surveillées

- **Kubernetes** (avec l'opérateur Strimzi pour Kafka) : le passage à l'échelle de chaque service irait au-delà d'un poste unique.
- **Iceberg avec un catalogue REST** : il deviendrait utile si un moteur SQL interactif (Trino) s'ajoute au lake.
- **Un registre de schémas** (Apicurio ou Confluent Schema Registry) : aujourd'hui, les contrats d'événements sont des schémas JSON versionnés dans `contracts/` et vérifiés en CI.
