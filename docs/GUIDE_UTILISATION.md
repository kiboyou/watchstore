# Guide d'utilisation de WatchStore

Ce guide s'adresse à une personne qui découvre la plateforme et veut l'installer, s'y connecter et s'en servir. Il ne
suppose aucune connaissance du code. Le détail technique est dans le [README](../README.md), les choix d'architecture
dans les [ADR](adr/README.md).

## 1. Ce que vous allez utiliser

WatchStore est une boutique de montres et sa plateforme de données. Deux applications web :

| Application | Adresse | Pour qui |
|---|---|---|
| **Boutique en ligne** | http://localhost:8090 | les clients : catalogue, panier, paiement, suivi de commande |
| **Console** | http://localhost:8080 | l'équipe interne : ventes, stock, alertes temps réel, supervision, comptes |

Et des outils d'administration : Grafana (supervision), Swagger (documentation des API), pgAdmin, Mongo Express, MinIO.

## 2. Installer et démarrer

**Prérequis** : Docker avec Compose v2.20 ou plus récent, `make` et `openssl`. Sous Windows : WSL 2 ou Git Bash.
Mémoire : allouez 6 à 8 Go à Docker (Docker Desktop : Settings > Resources > Memory).

```bash
make init       # une seule fois : crée le fichier .env (secrets aléatoires) et les clés de signature des jetons
make up-all     # démarre toute la plateforme (environ 5 minutes la première fois, moins d'une minute ensuite)
make urls       # affiche les adresses utiles
```

Pour une machine plus modeste, démarrez seulement ce dont vous avez besoin :

| Commande | Ce qui démarre | Mémoire environ |
|---|---|---|
| `make up` | bases, services, gateway, console et boutique | 1,2 Go |
| `make up-stream` | + Kafka, Debezium et le temps réel (alertes, KPI) | |
| `make up-obs` | + Prometheus, Grafana, Jaeger | |
| `make up-all` | tout, y compris le lake et ses traitements de nuit | 5,7 Go |

Pour voir la plateforme vivre, lancez du trafic simulé : `make demo` (Ctrl+C pour arrêter).

**Arrêter** : `make stop` met en pause (tout est conservé), `make down` supprime les conteneurs mais garde les données,
`make reset` efface aussi les données.

## 3. Se connecter à la console

Ouvrez http://localhost:8080. Le mot de passe de tous les comptes de démonstration est la valeur `DEMO_PASSWORD` du
fichier `.env` (générée par `make init`).

| Compte | Rôle | Ce qu'il voit |
|---|---|---|
| `admin@watchstore.local` | administrateur | tous les onglets |
| `analyst@watchstore.local` | analyste | vue d'ensemble, commandes, catalogue, logistique (lecture) |
| `logistics@watchstore.local` | logistique | vue d'ensemble, commandes, catalogue, logistique |
| `catalog_manager@watchstore.local` | gestion du catalogue | vue d'ensemble, catalogue (création et modification) |

La session dure tant que l'onglet du navigateur est ouvert ; le jeton est renouvelé automatiquement.

## 4. Les onglets de la console

| Onglet | À quoi il sert |
|---|---|
| **Vue d'ensemble** | chiffre d'affaires et commandes du jour, alertes qui arrivent en direct (rupture, pic de commandes, fraude) |
| **Commandes** | liste filtrable des commandes, statut, paiements refusés |
| **Catalogue** | les montres : recherche, fiche, création et modification (gestion du catalogue) |
| **Logistique** | stock par entrepôt, produits sous le seuil, taux de remplissage |
| **Flux & orchestration** | état des flux Kafka et des traitements temps réel et batch (admin) |
| **Observabilité** | santé des services, logs, accès refusés, journal d'audit (admin) |
| **Outils** | liens vers Grafana, Swagger, pgAdmin, MinIO… (admin) |
| **Comptes & accès** | création et gestion des comptes et des rôles (admin) |

Une pastille sur un onglet signale ce qui est « à traiter » (alertes critiques, paiements refusés, stock bas).
Chaque tableau se trie, se filtre et s'exporte en CSV.

## 5. Passer une commande dans la boutique

1. Ouvrez http://localhost:8090, choisissez une montre, ajoutez-la au panier.
2. Allez dans le panier puis **Commander** : e-mail, adresse de livraison, carte.
3. Le paiement est **simulé** : n'importe quel numéro valide est accepté, sauf une carte qui **finit par 0000**
   (refusée) et un montant au-dessus de 5 000 € (refusé). En cas de refus, le stock réservé est rendu.
4. La page de confirmation donne une référence. **Suivi** affiche ensuite la livraison et le code à donner au livreur.

Le compte client est facultatif : une commande en invité ne demande qu'un e-mail. Quelques secondes après le paiement,
la commande apparaît dans la console et le chiffre d'affaires de la minute est mis à jour.

## 6. Les démonstrations prêtes à l'emploi

Elles demandent le temps réel (`make up-stream` ou `make up-all`).

| Commande | Ce qui se passe |
|---|---|
| `make demo-rupture` | rafale de ventes sur une montre en série limitée : une alerte de rupture apparaît en direct |
| `make demo-refus` | paiements refusés : la commande est annulée et le stock rendu |
| `make chaos-stock` | le service Stock est arrêté 60 s : les commandes échouent vite (circuit breaker), Grafana le montre « dégradé » |
| `make chaos-spark` puis `make check-counts` | arrêt brutal du traitement temps réel, reprise automatique, comptages identiques |
| `make restore-lake VERSION=n` | historique d'une table du lake et retour à une version passée |
| `make quality-report` | rapport de qualité des données du lake (section 7) |
| `make load-test` | test de charge : latences, intégrité de la base sous charge, quotas (résultats : `tests/charge/README.md`) |
| `make backup-check` | sauvegarde des bases et restauration vérifiée |

## 7. Le rapport de qualité des données

Chaque nuit, les données de la veille passent de la zone `raw` à la zone `staging` du lake. Les règles de
[quality_rules.yaml](../data/lakehouse/conf/quality_rules.yaml) sont appliquées : les lignes conformes vont en
`staging`, les autres en `quarantine` avec la règle qu'elles ont violée.

Le résultat est conservé dans la table `consumption/quality_report` : pour chaque journée et chaque type de donnée
(commandes, stock, paiements, livraisons), le nombre de lignes lues, valides, rejetées et signalées, et le nombre de
rejets par règle. Pour le lire :

```bash
make quality-report            # 7 derniers jours
make quality-report DAYS=30    # 30 derniers jours
make lake-job j="staging.py orders --date 2026-12-14"   # recalculer une journée (le rapport est remplacé, pas doublé)
```

Les mêmes chiffres sont envoyés à Prometheus à chaque traitement.

## 8. Les outils d'administration

| Outil | Adresse | Usage |
|---|---|---|
| Grafana | http://localhost:3000 | tableaux « Santé » et « Indicateurs par rôle » |
| Swagger | http://localhost:8083 | contrats des API, essai des routes |
| Jaeger | http://localhost:16686 | parcours d'une requête à travers les services |
| Spark UI | http://localhost:4040 | traitements temps réel (onglet Structured Streaming) |
| pgAdmin | http://localhost:5050 | bases PostgreSQL |
| Mongo Express | http://localhost:8081 | catalogue MongoDB |
| MinIO | http://localhost:9001 | fichiers du lake |
| Traefik | http://localhost:8085 | routes de la gateway |

Tous les ports sont liés à `127.0.0.1` : rien n'est exposé sur le réseau.

## 9. En cas de problème

| Symptôme | Que faire |
|---|---|
| Un port est déjà utilisé | changez la variable `*_PORT` correspondante dans `.env` (par exemple `GRAFANA_PORT=3001`), puis relancez |
| La console affiche « session expirée » | reconnectez-vous ; le jeton dure 15 minutes et se renouvelle tant que l'onglet est ouvert |
| Aucune alerte ni KPI | le temps réel n'est pas démarré : `make up-stream`, puis `make demo` |
| Un service semble bloqué | `make ps` pour l'état, `make logs s=<service>` pour ses logs, `make restart s=<service>` |
| Docker manque de mémoire | démarrez moins de couches (`make up` puis seulement celles utiles) ou augmentez la mémoire de Docker |
| Après une mise à jour du code | `make build` puis `make up-all` |
