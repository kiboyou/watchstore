"""Test de couverture de maintenance.py : OPTIMIZE / VACUUM doivent passer sur toutes les tables Delta du lake.

Entrées : conf/catalog.yaml (chemin de chaque jeu, même règle que catalog_refresh.py) et maintenance.TABLES.
Vérifie : chaque table du catalogue est dans TABLES ; chaque topic de raw_ingest.TOPICS et chaque entité de
staging.DATASETS y figurent ; pas de doublon. Aucune session Spark n'est créée.
Prérequis : pyspark et delta-spark (sinon le module est sauté par importorskip). Lancement : cd lake && pytest -q.
"""
import sys
from pathlib import Path

import pytest

pytest.importorskip("pyspark")
pytest.importorskip("delta")
yaml = pytest.importorskip("yaml")

LAKE_DIR = Path(__file__).resolve().parents[1]
# En production les jobs s'importent entre eux par nom absolu (from common import ...) : même chemin ici.
sys.path.insert(0, str(LAKE_DIR / "jobs"))
import maintenance  # noqa: E402
from common import LAKE, ZONES  # noqa: E402


def test_toutes_les_tables_du_catalogue_sont_maintenues():
    cat = yaml.safe_load((LAKE_DIR / "conf" / "catalog.yaml").read_text(encoding="utf-8"))
    paths = {d.get("path") or f"{LAKE}/{d['zone']}/{d['name'].split('.', 1)[1]}" for d in cat["datasets"]}
    assert paths - set(maintenance.TABLES) == set()


def test_topics_raw_et_entites_staging_couverts():
    for t in ("orders", "payments", "inventory", "shipments", "clickstream", "catalog", "audit", "alerts"):
        assert f"{ZONES['raw']}/kafka/watchstore.{t}.v1" in maintenance.TABLES
    for e in ("orders", "inventory", "payments", "shipments"):
        assert f"{ZONES['staging']}/{e}" in maintenance.TABLES
        assert f"{ZONES['quarantine']}/{e}" in maintenance.TABLES
    assert len(maintenance.TABLES) == len(set(maintenance.TABLES))
