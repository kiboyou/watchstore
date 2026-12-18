# data/databases/mongo/seed

## 1. Présentation et rôle

Catalogue d'exemple : 34 vraies montres importées dans `catalog.products` au démarrage, puis mise à jour du compteur
d'identifiants. Utilisé par le conteneur ponctuel `seed-catalog` (`tools/compose.yaml`, socle) et monté aussi
sur `/seed` dans `mongo`. Les identifiants WS-000001 à WS-000034 sont ceux du stock initial de
`data/databases/postgres/sql/07_seed_reference.sql`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  J["02_exemples_produits.json"] -->|"mongoimport --mode upsert --upsertFields product_id"| MG[("catalog.products")]
  A["after_import.js"] -->|"counters.seq = max(seq, 34)"| MG
  SC["seed-catalog (image mongo)"] --> J & A
  ST["07_seed_reference.sql<br/>(stock PostgreSQL)"] -. mêmes product_id .- J
  CI["CI : tests PHP du catalogue"] -. lit .-> J
```

## 3. Structure détaillée

```
data/databases/mongo/seed/
├── 02_exemples_produits.json
└── after_import.js
```

| Fichier | Rôle |
|---|---|
| `02_exemples_produits.json` | tableau JSON (Extended JSON : `$numberInt`, `$date`) de 34 produits : `product_id`, `sku`, `name`, `brand`, `collection_name`, `category`, `gender`, `price_cents`, `currency`, `status`, `launch_date`, `description`, `images[]`, `attributes`, `promotion`, `tags`, `version`, `created_at`, `updated_at`. Répartition : 15 automatiques, 8 connectées, 7 quartz, 4 bracelets. JSON : pas de commentaire possible. |
| `after_import.js` | `counters.updateOne({_id: "product_id"}, {$max: {seq: 34}}, {upsert: true})` : le prochain produit créé reçoit WS-000035 |

## 4. Fonctionnement technique et fonctionnel

`mongoimport` en mode `upsert` sur `product_id` : relancer le seed remplace les 34 documents sans créer de doublon
(les produits créés par l'application ne sont pas touchés). `$max` garantit que le compteur ne recule jamais.
Chaque document respecte le validateur de `data/databases/mongo/init/01_catalog_collection.js` ; les `attributes` suivent
`contracts/catalog/attribute_templates.json`. La CI déclenche les tests PHP quand ce dossier change
(`.github/workflows/ci.yml`).

## 5. Flux de données et interactions

Entrée : le fichier JSON. Sortie : documents dans `catalog.products`, publiés ensuite par Debezium dans
`watchstore.catalog.v1` (profil `stream`) et lus par le lake. Message final `catalogue d'exemple importé`.

## 6. Démarrage et exécution

Automatique avec `make up` (après `mongo` sain). Rejouer : `make seed` (`seed-auth` et `seed-catalog`).
Variables utilisées par `seed-catalog` : `MONGO_ROOT_USER`, `MONGO_ROOT_PASSWORD`, `MONGO_VERSION`.

## 7. Exemples pratiques

```bash
make seed
docker compose logs seed-catalog | tail -2
# ... 34 document(s) imported successfully ...
# catalogue d'exemple importé
python3 -c "import json; print(len(json.load(open('data/databases/mongo/seed/02_exemples_produits.json'))))"
# 34
```

## 8. Guide de navigation et de maintenance

- Ajouter une montre : un objet dans le JSON (identifiant suivant, ex. WS-000035), passer `$max: {seq: 35}` dans
  `after_import.js`, et ajouter son stock dans `07_seed_reference.sql` (base neuve) ou par l'API Stock.
- Pièges : un prix doit rester un entier (`{"$numberInt": "..."}`), une date un `{"$date": "..."}` ; sinon le
  validateur refuse le document.

---
Parent : [data/databases/mongo](../README.md)
