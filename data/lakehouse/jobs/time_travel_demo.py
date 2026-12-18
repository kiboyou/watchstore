"""Démonstration de soutenance : historique, lecture d'une version passée, puis RESTORE.

Table : curated/fact_stock_snapshots. Sans argument : affiche les 5 dernières versions (version, timestamp,
operation). Avec un numéro de version : compte les lignes à cette version (versionAsOf) puis restaure la table
(restoreToVersion), ce qui crée une NOUVELLE version identique à l'ancienne (l'historique est conservé).
Lancement : make restore-lake VERSION=n (exec dans lake-batch). Limite : VACUUM 168 h (maintenance.py).
Le code s'exécute à l'import (pas de main) : ne pas l'importer depuis un autre module.
"""
import sys

from common import ZONES, spark
from delta.tables import DeltaTable

path = f"{ZONES['curated']}/fact_stock_snapshots"
s = spark("time-travel")
t = DeltaTable.forPath(s, path)
t.history(5).select("version", "timestamp", "operation").show(truncate=False)
if len(sys.argv) > 1:
    v = int(sys.argv[1])
    print(f"Lignes à la version {v} :", s.read.format("delta").option("versionAsOf", v).load(path).count())
    t.restoreToVersion(v)
    print(f"Table restaurée à la version {v}")
