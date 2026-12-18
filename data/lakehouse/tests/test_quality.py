"""Test du moteur de qualité sur un Spark local : une ligne invalide part en quarantaine avec sa règle.

Entrées : un DataFrame de trois lignes (une valide, un on_hand négatif, un product_id nul) et des règles injectées
par monkeypatch (load_rules remplacée : conf/quality_rules.yaml n'est pas lu). Vérifie le rapport
{read: 3, valid: 1, rejected: 2, warned: 0} et la présence de range:on_hand dans _violations.
Prérequis : pyspark et Java 17 (sinon le module est sauté par importorskip). Lancement : cd lake && pytest -q.
"""
import pytest

pyspark = pytest.importorskip("pyspark")
from jobs import quality  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    return SparkSession.builder.master("local[1]").appName("test-quality").getOrCreate()


def test_ligne_negative_en_quarantaine(spark, monkeypatch):
    monkeypatch.setattr(quality, "load_rules", lambda ds: [{"rule": "range", "column": "on_hand", "min": 0},
                                                         {"rule": "not_null", "columns": ["product_id"]}])
    df = spark.createDataFrame([("WS-000001", 3), ("WS-000002", -1), (None, 1)], "product_id string, on_hand int")
    valid, rejected, report = quality.split(df, "x")
    assert report == {"read": 3, "valid": 1, "rejected": 2, "warned": 0}
    assert rejected.filter("array_contains(_violations, 'range:on_hand')").count() == 1

