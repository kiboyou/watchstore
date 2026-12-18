# data/databases/mongo

## 1. Présentation et rôle

Initialisation et données d'exemple de MongoDB, la base du **catalogue** (ADR-002) : un document par montre avec un
tronc commun strict et des `attributes` propres à chaque catégorie. Conteneur `mongo` (image
`mongo:${MONGO_VERSION}` = 7.0, socle, `data/databases/compose.yaml`), lancé en **replica set à un nœud** `rs0` avec un
`keyFile` généré au démarrage et un cache WiredTiger plafonné à 0,25 Go.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  INIT["init/*.js<br/>(volume vide)"] --> MG[("mongo rs0<br/>catalog.products, catalog.counters")]
  SEED["seed/ (conteneur seed-catalog)"] -->|"mongoimport upsert + after_import.js"| MG
  CA["services/catalog-service (PHP)<br/>svc_catalog"] -->|"lecture / écriture"| MG
  MG -->|"change stream, svc_cdc"| DZ["Debezium → watchstore.catalog.v1"]
  LK["lake extract_reference.py<br/>backup"] -->|lecture| MG
  BK["make backup-check<br/>backup (mongodump)"] --> MG
  ME["mongo-express :8081"] -->|root| MG
```

Montages : `./data/databases/mongo/init` → `/docker-entrypoint-initdb.d:ro`, `./data/databases/mongo/seed` → `/seed:ro` (conteneurs
`mongo` et `seed-catalog`), volume `mongodata`. Le healthcheck lance `rs.initiate` au premier passage.

## 3. Structure détaillée

```
data/databases/mongo/
├── init/
│   ├── 00_replica_and_users.js
│   └── 01_catalog_collection.js
└── seed/
    ├── 02_exemples_produits.json
    └── after_import.js
```

| Chemin | Rôle |
|---|---|
| [init/](init/README.md) | utilisateurs (`svc_catalog`, `svc_cdc`, `backup`), collection `products` avec validateur et index, compteur `product_id` |
| [seed/](seed/README.md) | 34 montres réelles (WS-000001 à WS-000034) importées par `seed-catalog`, puis mise à jour du compteur |

## 4. Fonctionnement technique et fonctionnel

- **Replica set** : nécessaire aux transactions et au change stream lu par Debezium (ADR-018).
- **Utilisateurs** (base `admin`) : `svc_catalog` (readWrite `catalog`), `svc_cdc` (lecture `catalog`, `local`,
  `config` + `clusterMonitor`), `backup` (rôle `backup`). Le compte root (`MONGO_ROOT_USER`) sert à l'import et à
  Mongo Express.
- **Validateur** `$jsonSchema` strict sur `products` ; `attributes` libre côté base, contrôlé par le service selon
  `contracts/catalog/attribute_templates.json`.
- **Identifiants** `WS-NNNNNN` attribués par le service via `counters` (`findOneAndUpdate` + `$inc`).

## 5. Flux de données et interactions

Écritures : `services/catalog-service` (GraphQL `/v1/catalog`). Lectures : le service, Debezium (change stream complet),
le lake (`MONGO_BACKUP_URI`, dimension produits), la sauvegarde. Les identifiants `product_id` sont repris par
`inventory.stock_levels` et `orders.order_lines` (sans clé étrangère).

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `MONGO_VERSION` | version | `7.0` |
| `MONGO_PORT` | port hôte | `27017` |
| `MONGO_ROOT_USER` / `MONGO_ROOT_PASSWORD` | superutilisateur | `root` / `CHANGE_ME` |
| `MONGO_CATALOG_PWD`, `MONGO_CDC_PWD`, `MONGO_BACKUP_PWD` | utilisateurs applicatifs | `CHANGE_ME` |

```bash
make up            # init au premier démarrage, puis seed-catalog (idempotent)
make seed          # rejoue les données de démonstration
```

## 7. Exemples pratiques

```bash
docker compose exec mongo mongosh -u root -p "$MONGO_ROOT_PASSWORD" --quiet --eval \
  'db.getSiblingDB("catalog").products.countDocuments()'
# 34
docker compose exec mongo mongosh -u root -p "$MONGO_ROOT_PASSWORD" --quiet --eval 'rs.status().ok'
# 1
```

Mongo Express : http://localhost:8081 (`MONGO_EXPRESS_USER` / `MONGO_EXPRESS_PASSWORD`).

## 8. Guide de navigation et de maintenance

- Champ obligatoire nouveau : validateur dans `init/01_catalog_collection.js` (base neuve) + `collMod` à la main
  sur une base existante + exemples dans `seed/` + contrat GraphQL.
- Pièges : les scripts `init/` ne tournent que sur un volume vide (`make reset`). Sans replica set initialisé
  (healthcheck en échec), Debezium et les transactions échouent.
- Logs : `docker compose logs mongo seed-catalog`.

---
Parent : [infra](../README.md) · Sous-dossiers : [init](init/README.md) · [seed](seed/README.md)
