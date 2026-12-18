# data/databases/mongo/init

## 1. Présentation et rôle

Scripts exécutés par l'image `mongo` au **premier démarrage** (volume `mongodata` vide), depuis
`/docker-entrypoint-initdb.d`, dans l'ordre alphabétique : création des utilisateurs, puis de la collection
`catalog.products` avec son validateur, ses index et le compteur d'identifiants.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  IMG["image mongo<br/>(premier démarrage)"] --> A["00_replica_and_users.js"] --> B["01_catalog_collection.js"]
  A -->|"admin : svc_catalog, svc_cdc, backup"| MG[("mongo")]
  B -->|"catalog.products + index, catalog.counters"| MG
  MG --> CA["services/catalog-service"] & DZ["Debezium"] & LK["lake / backup"]
```

## 3. Structure détaillée

```
data/databases/mongo/init/
├── 00_replica_and_users.js
└── 01_catalog_collection.js
```

| Fichier | Rôle |
|---|---|
| `00_replica_and_users.js` | crée `svc_catalog`, `svc_cdc` et `backup` dans `admin` à partir des variables `MONGO_*_PWD` |
| `01_catalog_collection.js` | collection `products` (validateur strict), 6 index, document `counters{_id: "product_id", seq: 0}` |

## 4. Fonctionnement technique et fonctionnel

**Validateur de `products`** (`validationLevel: strict`, `validationAction: error`). Champs obligatoires :
`product_id` (motif `^WS-[0-9]{6}$`), `sku`, `name` (2 à 120 caractères), `brand`, `category` (`automatique`,
`quartz`, `connectee`, `bracelet`), `price_cents` (entier ≥ 1, en centimes comme PostgreSQL), `currency` (`EUR`),
`status` (`active`, `inactive`), `launch_date` (date, sert à la règle Black Friday), `attributes` (objet),
`created_at`, `updated_at`. Facultatifs typés : `collection_name`, `gender`, `description` (≤ 4000), `images[]`
(`object_key` dans le bucket `watchstore-media`, `role` main/dial/side/strap/lifestyle, `alt`), `promotion`
(`code`, `percent` 1 à 90, `starts_at`, `ends_at`), `tags[]`, `version` (verrou optimiste), `archived_at`.

**Index** : `uq_product_id`, `uq_sku` (uniques) ; `txt_search` (texte français, poids name 10, brand 5,
description 1) ; `idx_cat_status_price` ; `idx_brand_status` ; `idx_diametre` (creux, `attributes.diametre_mm`).

Le replica set lui-même n'est pas initialisé ici mais par le healthcheck du conteneur (`rs.initiate`).

## 5. Flux de données et interactions

Entrées : `MONGO_CATALOG_PWD`, `MONGO_CDC_PWD`, `MONGO_BACKUP_PWD` (environnement du conteneur). Sorties :
utilisateurs utilisés par `services/catalog-service` (`MONGO_URI`), `data/kafka/connect/connectors/mongo-catalog.json`,
`data/lakehouse/compose.yaml` (`MONGO_BACKUP_URI`) et `tools/backup/backup_restore.sh`.

## 6. Démarrage et exécution

Automatique au premier `make up`. Rejouer : `make reset && make up` (efface les données). Lancement manuel de
`01_catalog_collection.js` sur une base vide : `mongosh "$MONGO_URI" 01_catalog_collection.js`.

## 7. Exemples pratiques

```bash
docker compose exec mongo mongosh -u root -p "$MONGO_ROOT_PASSWORD" --quiet --eval \
  'db.getSiblingDB("catalog").products.getIndexes().map(i => i.name)'
# [ '_id_', 'uq_product_id', 'uq_sku', 'txt_search', 'idx_cat_status_price', 'idx_brand_status', 'idx_diametre' ]
docker compose exec mongo mongosh -u root -p "$MONGO_ROOT_PASSWORD" --quiet --eval \
  'db.getSiblingDB("catalog").products.find({$text:{$search:"automatique acier"}}).explain("executionStats").executionStats.totalDocsExamined'
```

## 8. Guide de navigation et de maintenance

- Modifier le validateur sur une base existante : `db.runCommand({collMod: "products", validator: {...}})`.
- Utilisateurs (`svc_catalog`, `svc_cdc`, `backup`) : uniquement dans `00_replica_and_users.js` ;
  `01_catalog_collection.js` ne crée que la collection, ses index et le compteur.
- Pièges : un document du seed qui ne respecte pas le validateur fait échouer `mongoimport`.

---
Parent : [data/databases/mongo](../README.md)
