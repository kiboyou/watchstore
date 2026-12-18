"""Affiche le rapport de qualité conservé (consumption/quality_report), par journée et par entité.

Usage : make quality-report            (7 derniers jours)
        make quality-report DAYS=30
Lecture seule. Colonnes : process_date, entity, read, valid, rejected, warned, taux de rejet en %, puis le détail
des lignes rejetées par règle (metric = regle:<règle>:<colonne>).
Le code s'exécute à l'import (pas de main) : ne pas l'importer depuis un autre module.
"""
import sys

from common import ZONES, spark
from delta.tables import DeltaTable
from pyspark.sql import functions as F

days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
path = f"{ZONES['consumption']}/quality_report"
s = spark("quality-report")
if not DeltaTable.isDeltaTable(s, path):
    print(f"{path} absent : lancez d'abord un job staging (make lake-job j=\"staging.py orders\").")
    sys.exit(0)
r = s.read.format("delta").load(path).where(F.col("process_date") >= F.date_sub(F.current_date(), days))
main = ["read", "valid", "rejected", "warned"]
summary = (r.where(F.col("metric").isin(main)).groupBy("process_date", "entity").pivot("metric", main).sum("value")
           .withColumn("rejet_pct", F.round(100 * F.col("rejected") / F.greatest(F.col("read"), F.lit(1)), 2))
           .orderBy(F.desc("process_date"), "entity"))
print(f"Rapport de qualité, {days} derniers jours")
summary.show(200, truncate=False)
print("Détail par règle (lignes en échec)")
(r.where(F.col("metric").startswith("regle:")).select("process_date", "entity", "metric", "value")
 .orderBy(F.desc("process_date"), "entity", "metric").show(200, truncate=False))
