# data/lakehouse/tests : tests unitaires du lakehouse

## 1. Présentation et rôle

Tests pytest exécutés sur un Spark **local** (`local[1]`), sans MinIO, Kafka ni conteneur. Deux modules :
`test_quality.py` couvre le moteur de qualité (`jobs/quality.py`) : une ligne invalide doit partir en quarantaine
avec le nom de la règle violée ; `test_maintenance.py` vérifie que `maintenance.py` traite toutes les tables Delta
du lake (catalogue, topics raw, entités staging), sans créer de session Spark.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  CI["CI : job lake<br/>ruff check lake && cd lake && pytest -q"] --> T["tests/test_quality.py"]
  CI --> TM["tests/test_maintenance.py"]
  TM -->|"import maintenance (jobs/ dans sys.path)"| MA["jobs/maintenance.py"]
  TM -->|"lecture"| CAT["conf/catalog.yaml"]
  T -->|"from jobs import quality"| Q["jobs/quality.py"]
  T -->|"SparkSession local[1]"| SP["pyspark (JVM 17)"]
```

Entrant : la CI (`.github/workflows/ci.yml`, filtre `data/lakehouse/**`) et le développeur. Sortant : `jobs/quality.py`
(import Python), pyspark.

## 3. Structure détaillée

```
tests/
├── test_maintenance.py
├── test_quality.py
└── README.md
```

| Fichier | Rôle |
|---|---|
| `test_maintenance.py` | `test_toutes_les_tables_du_catalogue_sont_maintenues` (chaque chemin de `conf/catalog.yaml`, calculé comme dans `catalog_refresh.py`, est dans `maintenance.TABLES`) et `test_topics_raw_et_entites_staging_couverts` (8 topics raw, 4 entités staging et quarantine, pas de doublon) |
| `test_quality.py` | Fixture `spark` (session locale, portée module) et `test_ligne_negative_en_quarantaine` |

`pyproject.toml` (dossier parent) définit `pythonpath = ["."]` : c'est ce qui rend `from jobs import quality` possible.
`test_maintenance.py` ajoute en plus `jobs/` au `sys.path`, car `maintenance.py` importe les autres jobs par nom
absolu (`from raw_ingest import TOPICS`), comme sous `spark-submit`.

## 4. Fonctionnement technique et fonctionnel

`quality.load_rules` est remplacée par `monkeypatch` (le YAML n'est pas lu) avec deux règles : `range on_hand min 0`
et `not_null product_id`. Données : `("WS-000001", 3)`, `("WS-000002", -1)`, `(None, 1)`. Attendu :
`{"read": 3, "valid": 1, "rejected": 2, "warned": 0}` et une ligne rejetée portant `range:on_hand`.
`pytest.importorskip("pyspark")` saute le module si pyspark n'est pas installé (`test_maintenance.py` demande aussi
`delta-spark` et `pyyaml`).

## 5. Flux de données et interactions

DataFrame en mémoire → `quality.split` → trois résultats comparés aux attentes. Aucune écriture.

## 6. Démarrage et exécution

```bash
pip install pyspark==3.5.2 delta-spark==3.2.0 pyyaml prometheus-client pytest ruff   # comme la CI
cd lake && pytest -q
```

Prérequis : Python ≥ 3.11 (`pyproject.toml`), Java 17 pour la JVM de Spark. Aucune variable d'environnement.

## 7. Exemples pratiques

```
$ cd lake && pytest -q
...                                                                      [100%]
3 passed
```

Sans pyspark : `2 skipped` (un par module).

## 8. Guide de navigation et de maintenance

- Ajouter un test de règle (`unique`, `allowed`, `freshness`) sur le même modèle : `monkeypatch` de `load_rules`
  et petit DataFrame. `referential` demande une table Delta : prévoir `delta-spark` et un chemin temporaire.
- Non couverts : `staging.py`, `curated.py`, `consumption.py` (dépendent de MinIO) ; `chispa` est disponible dans
  l'extra `dev` pour comparer des DataFrames.
- Un test lent au premier lancement : démarrage de la JVM Spark (quelques secondes).

---

Liens : [README parent (data/lakehouse/)](../README.md) · [jobs/](../jobs/README.md)
