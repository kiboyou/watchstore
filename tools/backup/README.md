# tools/backup/ : sauvegarde et restauration vérifiée

## 1. Présentation et rôle

Ce dossier contient le script qui prouve que les données **peuvent être sauvegardées et restaurées** (livrable du
volet 1). Un seul appel, `make backup-check`, fait quatre choses :

1. sauvegarde **tous les schémas PostgreSQL lisibles par `backup_ro`** (découverts dans la base : `orders`,
   `inventory`, `payments`, `auth`, `analytics`, `logs`, `shop`, `audit`, et tout schéma ajouté ensuite par l'init ou
   `make db-add-schema`), un fichier `pg_dump` au format custom par schéma, et la base MongoDB `catalog`
   (`mongodump`, archive gzip) ;
2. copie la sauvegarde dans le bucket MinIO `watchstore-backups` (versionné par `data/databases/minio/init.sh`) ;
3. restaure les dumps PostgreSQL dans une base jetable `restore_check`, compare les comptages de **toutes** les tables
   avec la base réelle, puis supprime la base jetable ;
4. restaure l'archive MongoDB dans une base jetable `restore_check` (`catalog.*` renommé `restore_check.*`), compare
   chaque collection au nombre de documents sauvegardés, puis supprime ces collections.

Le script ne tourne pas sur la machine : il est le point d'entrée de l'image `tools/backup`, lancée en
conteneur ponctuel (service `backup`, profil `backup`, `tools/compose.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  MK["make backup-check"] -->|"docker compose --profile backup run --rm --build backup"| B["conteneur backup<br/>backup_restore.sh"]
  B -->|"pg_dump (rôle backup_ro)"| PG[("PostgreSQL<br/>schémas lisibles par backup_ro")]
  B -->|"mongodump (utilisateur backup)"| MG[("MongoDB<br/>base catalog")]
  B -->|"mc cp (S3)"| MI[("MinIO<br/>watchstore-backups")]
  B -->|"createdb / pg_restore / psql (POSTGRES_USER)"| RC[("PostgreSQL<br/>base jetable restore_check")]
  B -->|"mongorestore / mongoexport / mongoimport --drop (root)"| MRC[("MongoDB<br/>base jetable restore_check")]
```

| Sens | Avec | Protocole | Détail |
|---|---|---|---|
| Entrant | `Makefile` (cible `backup-check`) | `docker compose run` | Seul déclencheur ; aucun cron ne le lance (`data/cron/ofelia.ini` ne contient pas de sauvegarde) |
| Sortant | `postgres:5432` | SQL | `pg_dump` avec `backup_ro` (lecture seule, droits posés par `data/databases/postgres/init/00_roles_and_schemas.sh`) ; restauration et comptages avec le superutilisateur `POSTGRES_USER` |
| Sortant | `mongo:27017` | protocole MongoDB | Dump avec l'utilisateur `backup` (rôle `backup`, `data/databases/mongo/init/00_replica_and_users.js`), replica set `rs0` ; restauration de contrôle, comptages et nettoyage avec l'utilisateur root (`MONGO_ROOT_USER`) |
| Sortant | `minio:9000` | S3 | Alias `minio`, copie récursive vers `watchstore-backups/<horodatage>/` |

## 3. Structure détaillée

```
tools/backup/
├── README.md
└── backup_restore.sh
```

| Fichier | Rôle |
|---|---|
| `backup_restore.sh` | Script complet (sauvegarde, copie, restauration, comparaison). Copié dans l'image par `tools/backup/Dockerfile` sous `/usr/local/bin/backup_restore.sh`, qui en fait l'`ENTRYPOINT`. **Point d'entrée.** |

Fichiers liés hors du dossier : `tools/backup/Dockerfile` (image : base `postgres:${POSTGRES_VERSION}` Alpine
+ `mongodb-tools` + `minio-client`), service `backup` de `tools/compose.yaml`, cible `backup-check` du `Makefile`.

## 4. Fonctionnement technique et fonctionnel

| Étape | Commande | Détail |
|---|---|---|
| Préparation | `STAMP=$(date +%Y%m%d_%H%M%S)` | Dossier `/backups/<STAMP>/` dans le conteneur |
| Liste des schémas | `psql` (`backup_ro`) | `pg_namespace` filtré par `has_schema_privilege(..., 'USAGE')`, hors `public`, `information_schema`, `pg_*` |
| Dump PostgreSQL | `pg_dump -n <schéma> -Fc` | Un fichier par schéma de la liste, utilisateur `backup_ro`, mot de passe `BACKUP_DB_PWD` |
| Dump MongoDB | `mongodump --db=catalog --archive --gzip` | Fichier `catalog.archive` ; son journal (« done dumping `catalog.<collection>` (N documents) ») donne la liste des collections et leurs comptages |
| Copie | `mc cp --recursive /backups/<STAMP>/` | Contenu copié vers `minio/watchstore-backups/<STAMP>/` ; `mc` ou `mcli` selon ce que l'image fournit |
| Base jetable | `dropdb --if-exists` puis `createdb restore_check` | Le `dropdb` initial nettoie un essai interrompu |
| Restauration | `pg_restore --no-owner` | Tous les dumps dans `restore_check` |
| Comparaison | `SELECT count(*)` | Toutes les tables des schémas sauvegardés (`pg_class`, `relkind` `r` ou `p`, partitions exclues : comptées via leur parent), base réelle contre `restore_check` ; arrêt au premier écart (`ÉCHEC ...`, code retour 1) |
| Nettoyage | `dropdb restore_check` | |
| Restauration MongoDB | `mongorestore --drop --nsFrom 'catalog.*' --nsTo 'restore_check.*'` | Utilisateur root |
| Comparaison MongoDB | `mongoexport ... \| wc -l` | Chaque collection restaurée contre le nombre de documents du journal de `mongodump` ; arrêt au premier écart |
| Nettoyage MongoDB | `mongoimport --drop --file=/dev/null` | Vide chaque collection de `restore_check` (l'image n'a pas `mongosh`) : MongoDB supprime la base avec sa dernière collection. Puis `Sauvegarde <STAMP> restaurée et vérifiée (PostgreSQL et MongoDB)` |

Règles :

- `set -euo pipefail` : toute commande en échec arrête le script avec un code non nul.
- Un schéma n'est sauvegardé que si `backup_ro` y a `USAGE` (posé par l'init, `data/databases/postgres/add-schema.sh` et,
  pour `audit`, `data/databases/postgres/sql/09_audit.sql`).
- MongoDB est comparé au nombre de documents **sauvegardés** (instantané du dump), PostgreSQL à la base réelle
  au moment du comptage.
- Le dossier `/backups` est dans le conteneur, supprimé par `--rm` : la copie durable est celle de MinIO.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  autonumber
  participant B as backup_restore.sh
  participant PG as PostgreSQL
  participant MG as MongoDB
  participant MI as MinIO
  B->>PG: liste des schémas lisibles (backup_ro)
  B->>PG: pg_dump -n <schéma> pour chacun (backup_ro)
  B->>MG: mongodump --db=catalog (backup)
  B->>MI: mc cp /backups/STAMP/ vers watchstore-backups/STAMP/
  B->>PG: createdb restore_check puis pg_restore de chaque dump
  loop chaque table des schémas sauvegardés
    B->>PG: count(*) base watchstore
    B->>PG: count(*) base restore_check
  end
  B->>PG: dropdb restore_check
  B->>MG: mongorestore catalog.* vers restore_check.* (root)
  loop chaque collection
    B->>MG: mongoexport restore_check.<collection> (comptage)
  end
  B->>MG: mongoimport --drop vide (suppression de restore_check)
```

## 6. Démarrage et exécution

Prérequis : socle démarré (`make up`) ; `postgres` et `mongo` sains, `minio-init` terminé (conditions `depends_on`
du service `backup`).

| Variable | Rôle | Défaut (`.env.example`) |
|---|---|---|
| `POSTGRES_USER` | Superutilisateur pour créer, restaurer et compter | `postgres` |
| `POSTGRES_PASSWORD` | Son mot de passe | `CHANGE_ME` (aléatoire après `make init`) |
| `POSTGRES_DB` | Base sauvegardée | `watchstore` |
| `BACKUP_DB_PWD` | Mot de passe du rôle `backup_ro` | `CHANGE_ME` |
| `MONGO_BACKUP_PWD` | Mot de passe de l'utilisateur MongoDB `backup` | `CHANGE_ME` |
| `MONGO_ROOT_USER` / `MONGO_ROOT_PASSWORD` | Restauration de contrôle MongoDB (écriture dans `restore_check`) | `root` / `CHANGE_ME` |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | Accès à MinIO | `watchstore` / `CHANGE_ME` |
| `TZ` | Fuseau de l'horodatage du dossier | `Europe/Paris` |

```bash
make backup-check        # = docker compose --profile backup run --rm --build backup
```

## 7. Exemples pratiques

Sortie attendue (comptages variables) :

```
Schémas sauvegardés : analytics audit auth inventory logs orders payments shop
...
OK analytics.kpi_windows : 1830 lignes
OK audit.events : 57 lignes
OK auth.users : 4 lignes
...
OK orders.customers : 161 lignes
OK orders.orders : 412 lignes
...
OK shop.accounts : 3 lignes
OK catalog.products : 120 documents
OK catalog.counters : 1 documents
Sauvegarde 20261104_101500 restaurée et vérifiée (PostgreSQL et MongoDB)
```

Lister les sauvegardes dans MinIO (console http://localhost:9001, ou en ligne de commande) :

```bash
docker compose run --rm --entrypoint sh minio-init -c \
  'mc alias set m http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null; mc ls m/watchstore-backups/'
```

Restaurer à la main un schéma depuis un dump téléchargé : `pg_restore -h localhost -U postgres -d <base> --no-owner orders.dump`.

| Pour… | Ouvrir |
|---|---|
| Changer les schémas ou tables vérifiés | `backup_restore.sh` (requêtes `SCHEMAS` et `TABLES`) ; un schéma est pris dès que `backup_ro` peut le lire |
| Ajouter un outil à l'image | `tools/backup/Dockerfile` |
| Changer les variables passées | service `backup` de `tools/compose.yaml` |

## 8. Guide de navigation et de maintenance

- **Nouveau service avec données** : rien à faire ici ; son schéma est sauvegardé et ses tables comparées dès que
  `backup_ro` y a `USAGE` (init, ou `make db-add-schema`).
- **`ÉCHEC <table>`** : une écriture a eu lieu entre le dump et le comptage (le générateur de trafic tournait) ;
  relancer sans `make demo` en cours.
- **`pg_dump: error: permission denied`** : une table ou séquence créée hors du rôle `svc_<nom>` n'a pas reçu le
  `GRANT SELECT` à `backup_ro` (les droits par défaut ne valent que pour les objets créés par `svc_<nom>`). Cas
  connu sur une base initialisée avant cette correction : `permission denied for sequence events_id_seq` (schéma
  `audit`) ; appliquer la migration `data/databases/postgres/migrations/2026-11-05_backup_ro_audit.sql`.
- **Version de `pg_dump`** : l'image part de la même image PostgreSQL que le serveur ; `POSTGRES_VERSION` doit rester
  une variante `-alpine` (le Dockerfile utilise `apk`).
- Logs : la sortie s'affiche directement dans le terminal de `make backup-check` (conteneur `--rm`) ; elle passe aussi
  par Fluent Bit vers Loki (`service` = nom du conteneur).

## 9. Image Docker

`tools/backup/Dockerfile` construit l'image `watchstore/backup:dev` du conteneur ponctuel `backup` (profil `backup`,
`tools/compose.yaml`), lancé par `make backup-check` (`docker compose --profile backup run --rm --build backup`).

| Élément | Détail |
|---|---|
| Base | `postgres:${POSTGRES_VERSION}` : `pg_dump` et `pg_restore` ont la version du serveur. `POSTGRES_VERSION` doit être une variante `-alpine` (paquets installés avec `apk`) |
| Paquets | `bash`, `mongodb-tools`, `minio-client` ; lien `mc` vers `mcli` (le script appelle l'un ou l'autre) |
| Point d'entrée | `tools/backup/backup_restore.sh`, copié dans `/usr/local/bin` ; dossier de travail `/backups` |

| Variable | Rôle | Défaut |
|---|---|---|
| `POSTGRES_VERSION` (build) | base de l'image | `16-alpine` |
| `BACKUP_DB_PWD`, `MONGO_BACKUP_PWD` | comptes de lecture | générés par `make init` |

Ajouter un schéma ou une table vérifiée : `backup_restore.sh` (pas le Dockerfile).

---
Liens : [README parent](../README.md) · [tools/compose.yaml](../compose.yaml)
