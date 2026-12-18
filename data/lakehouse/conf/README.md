# data/lakehouse/conf : configuration déclarative du lakehouse

## 1. Présentation et rôle

Deux fichiers YAML qui décrivent le lake **sans code** : le catalogue des jeux de données (qui possède quoi,
données personnelles, rôles d'accès, fréquence) et les règles de qualité appliquées en staging et sur
`dim_products`. Ils sont copiés dans l'image Spark (`/opt/lake/conf/`) et lus par les jobs en chemin relatif.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  CAT["catalog.yaml"] -->|"lu par"| CR["jobs/catalog_refresh.py<br/>(cron 04:00)"]
  CR -->|"+ version Delta, date, lignes"| HTML["docs/lake/out/catalog.html"]
  QR["quality_rules.yaml"] -->|"load_rules()"| Q["jobs/quality.py"]
  Q --> ST["jobs/staging.py"]
  Q --> ER["jobs/extract_reference.py"]
  ST -->|"rejets"| QU[("quarantine/&lt;entité&gt;")]
```

Entrant : rien (fichiers statiques, versionnés). Sortant : lus par `catalog_refresh.py` et `quality.py`
(protocole : fichier local dans l'image, reconstruite à chaque modification).

## 3. Structure détaillée

```
conf/
├── catalog.yaml
├── quality_rules.yaml
└── README.md
```

| Fichier | Rôle |
|---|---|
| `catalog.yaml` | Catalogue de données (ADR-006) : 16 entrées `datasets` (3 raw, 4 staging, 7 curated, 2 consumption) avec `name`, `zone`, `path` facultatif, `source`, `owner`, `pii`, `access`, `refresh`, `description`. **Configuration.** |
| `quality_rules.yaml` | Règles de qualité par jeu : `staging_orders`, `fact_stock_snapshots` (staging inventory), `staging_payments`, `staging_shipments`, `dim_products`. **Configuration.** |

## 4. Fonctionnement technique et fonctionnel

**Catalogue** : chemin d'une table = `path` s'il est donné, sinon `s3a://watchstore-lake/<zone>/<nom après le point>`.
`catalog_refresh.py` ajoute version Delta, date de mise à jour et nombre de lignes, sans modifier le YAML.
Une table déclarée mais pas encore écrite apparaît sans version.

**Qualité** : chaque entrée est `{ rule, columns|column, …, blocking }`.

| Règle | Paramètres | Violation |
|---|---|---|
| `not_null` | `columns` | une des colonnes est nulle |
| `range` | `column`, `min` et/ou `max` | valeur hors bornes (nulle : ignorée) |
| `allowed` | `column`, `values` | valeur hors liste |
| `unique` | `columns` | 2e occurrence et suivantes |
| `referential` | `column`, `against: table.colonne`, `zone` (défaut curated) | valeur absente de la référence ; table absente → règle sautée (`*_skipped`) |
| `freshness` | `column`, `max_delay_hours` | plus vieux que début du jour traité − N h, ou plus de 5 min dans le futur |

`blocking: true` (défaut) → quarantaine avec le nom de la règle dans `_violations` ; `blocking: false` → la ligne
passe, la violation est suffixée `:warn` et comptée dans `warned`.

Règles métier notables : `total_cents` entre 0 et 100 000 000 ; `on_hand >= 0` ; `capacity_units >= 1` ;
`warehouse_id` doit exister dans `dim_warehouses` (extraite à 00:30, avant le staging) ; `amount_cents >= 1` ;
`event_type` des paiements limité à `payment_captured`, `payment_refused` ; `customer_key` nul seulement signalé
(absent des événements de changement de statut) ; prix produit ≥ 1 centime.

## 5. Flux de données et interactions

`staging.py <entité>` → `quality.split(df, DATASETS[entité])` → `load_rules` lit la section → colonnes
`_violations` → valides en `staging/`, rejets en `quarantine/` → rapport `{read, valid, rejected, warned}` poussé
en métrique `watchstore_batch_rows`.

## 6. Démarrage et exécution

Aucun lancement propre. Après modification : reconstruire l'image (`docker compose --profile stream --profile lake
up -d --build lake-batch lake-ingest`), puis relancer le job concerné (`make lake-job j="staging.py orders --date …"`).
Aucune variable d'environnement.

## 7. Exemples pratiques

```yaml
# Ajouts possibles : date d'expédition obligatoire, commandes à 0 € seulement signalées
staging_shipments:
  - { rule: not_null, columns: [shipped_at] }
staging_orders:
  - { rule: range, column: total_cents, min: 1, blocking: false }
```

```bash
make lake-job j="catalog_refresh.py" && xdg-open docs/lake/out/catalog.html
```

## 8. Guide de navigation et de maintenance

- Nouveau jeu de qualité : ajouter la section ici **et** son nom dans `DATASETS` de `jobs/staging.py`.
- Nouveau type de règle : `jobs/quality.py` (`_violation`), puis un test dans `data/lakehouse/tests/`.
- Nouvelle table : une entrée dans `catalog.yaml` (et la règle d'accès / PII à jour).
- Erreur `Règle inconnue` : faute de frappe dans `rule`. Une colonne inexistante fait échouer le job Spark
  (`AnalysisException`) : lire `docker compose logs cron`.

---

Liens : [README parent (data/lakehouse/)](../README.md) · [docs/lake/zones.md](../../../docs/lake/zones.md)
