"""Moteur de règles de qualité (conf/quality_rules.yaml). Sépare un DataFrame en lignes valides et rejetées.

Règle bloquante violée => quarantaine, avec le nom de la règle. Règle non bloquante => comptée seulement.

Règles disponibles (toutes contrôlées ligne à ligne) :
  not_null     columns: [...]                  une des colonnes est nulle
  range        column, min et/ou max           valeur hors bornes
  allowed      column, values: [...]           valeur hors liste
  unique       columns: [...]                  2e occurrence et suivantes de la même clé
  referential  column, against: table.colonne  valeur absente de la table de référence (zone curated
                                               par défaut, ou `zone:`). Valeur nulle : non contrôlée
                                               (c'est le rôle de not_null). Table de référence absente :
                                               règle sautée avec un avertissement (compteur *_skipped).
  freshness    column, max_delay_hours         horodatage antérieur au début de la journée traitée
                                               (process_date) moins max_delay_hours, ou dans le futur
                                               (plus de 5 min) : événement en retard ou horloge faussée.

Entrées : un DataFrame et le nom d'un jeu de règles (section de conf/quality_rules.yaml). Les règles
referential lisent la table de référence Delta sous ZONES[zone] (common.py).
Sortie de split() : (valides sans _violations, rejetés avec _violations et rejected_at, rapport
{read, valid, rejected, warned, *_skipped}). Utilisé par staging.py et extract_reference.py ; testé par
data/lakehouse/tests/test_quality.py.
"""
from __future__ import annotations  # list[dict], tuple[...] : l'image Spark a Python 3.8

import logging
from functools import reduce

import yaml
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.window import Window

log = logging.getLogger("watchstore.lake.quality")
FUTURE_TOLERANCE_MINUTES = 5


def load_rules(dataset: str, path: str = "conf/quality_rules.yaml") -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f).get(dataset, [])


def _reference_path(table: str, zone: str) -> str:
    try:                                   # exécution normale : jobs/ est dans le chemin (spark-submit jobs/x.py)
        from common import ZONES
    except ImportError:                    # tests : `from jobs import quality`
        from jobs.common import ZONES
    return f"{ZONES[zone]}/{table}"


def _load_reference(df: DataFrame, table: str, zone: str) -> DataFrame | None:
    """Table de référence Delta, ou None si elle n'existe pas encore (premier démarrage)."""
    from delta.tables import DeltaTable
    s = df.sparkSession
    path = _reference_path(table, zone)
    if not DeltaTable.isDeltaTable(s, path):
        return None
    return s.read.format("delta").load(path)


def _violation(rule: dict, df: DataFrame, stats: dict[str, int]) -> tuple[DataFrame, Column | None]:
    """Renvoie le DataFrame (éventuellement enrichi de colonnes techniques _q_*) et la condition de violation.
    None = règle non évaluable (sautée)."""
    kind = rule["rule"]
    if kind == "not_null":
        return df, reduce(lambda a, b: a | b, [F.col(c).isNull() for c in rule["columns"]])
    if kind == "range":
        c = F.col(rule["column"])
        cond = F.lit(False)
        if "min" in rule:
            cond = cond | (c < rule["min"])
        if "max" in rule:
            cond = cond | (c > rule["max"])
        return df, F.coalesce(cond, F.lit(False))          # valeur nulle : rôle de not_null
    if kind == "allowed":
        return df, F.coalesce(~F.col(rule["column"]).isin(rule["values"]), F.lit(False))
    if kind == "unique":
        w = Window.partitionBy(*rule["columns"]).orderBy(F.lit(1))
        name = "_q_dup_" + "_".join(rule["columns"])
        df = df.withColumn(name, F.row_number().over(w) > 1)
        return df, F.col(name)
    if kind == "referential":
        column = rule["column"]
        table, ref_col = rule["against"].split(".", 1)
        ref = _load_reference(df, table, rule.get("zone", "curated"))
        if ref is None:
            stats[f"referential_{table}_skipped"] = 1
            log.warning("règle referential %s -> %s sautée : table de référence absente", column, rule["against"])
            return df, None
        flag = f"_q_ref_{column}"
        keys = ref.select(F.col(ref_col).cast("string").alias(flag)).where(F.col(flag).isNotNull()).distinct()
        df = (df.join(F.broadcast(keys.withColumn(flag + "_ok", F.lit(True))),
                      F.col(column).cast("string") == F.col(flag), "left").drop(flag))
        return df, F.col(column).isNotNull() & F.col(flag + "_ok").isNull()
    if kind == "freshness":
        c = F.col(rule["column"])
        hours = int(rule.get("max_delay_hours", 24))
        if "process_date" in df.columns:
            day_start = F.col("process_date").cast("timestamp")
        else:
            day_start = F.date_trunc("day", F.current_timestamp())
        too_old = c < day_start - F.expr(f"INTERVAL {hours} HOURS")
        in_future = c > F.current_timestamp() + F.expr(f"INTERVAL {FUTURE_TOLERANCE_MINUTES} MINUTES")
        return df, F.coalesce(too_old | in_future, F.lit(False))
    raise ValueError(f"Règle inconnue : {kind}")


def split(df: DataFrame, dataset: str) -> tuple[DataFrame, DataFrame, dict[str, int]]:
    rules = load_rules(dataset)
    stats: dict[str, int] = {}
    df = df.withColumn("_violations", F.array().cast("array<string>"))
    for r in rules:
        df, bad = _violation(r, df, stats)
        if bad is None:
            continue
        label = f"{r['rule']}:{r.get('column') or ','.join(r.get('columns', []))}" + ("" if r.get("blocking", True) else ":warn")
        df = df.withColumn("_violations", F.when(bad, F.array_union("_violations", F.array(F.lit(label)))).otherwise(F.col("_violations")))
    df = df.drop(*[c for c in df.columns if c.startswith("_q_")]).cache()
    blocking = F.exists("_violations", lambda v: ~v.endswith(":warn"))
    valid = df.filter(~blocking).drop("_violations")
    rejected = df.filter(blocking).withColumn("rejected_at", F.current_timestamp())
    warned = df.filter(~blocking & (F.size("_violations") > 0))   # règles non bloquantes : comptées seulement
    report = {"read": df.count(), "valid": valid.count(), "rejected": rejected.count(), "warned": warned.count(), **stats}
    return valid, rejected, report


REPORT_SCHEMA = "dataset STRING, entity STRING, process_date DATE, metric STRING, value LONG, computed_at TIMESTAMP"


def save_report(s, path: str, dataset: str, entity: str, day: str, report: dict[str, int]) -> None:
    """Rapport de qualité conservé : une ligne par mesure (read, valid, rejected, warned, puis une par règle).

    Table Delta partitionnée par process_date ; on réécrit seulement (process_date, entity) : relancer le job
    sur la même journée remplace le rapport au lieu de le doubler. L'historique Delta garde les versions passées.
    """
    rows = [(dataset, entity, k, int(v)) for k, v in report.items()]
    df = (s.createDataFrame(rows, "dataset STRING, entity STRING, metric STRING, value LONG")
          .withColumn("process_date", F.lit(day).cast("date"))
          .withColumn("computed_at", F.current_timestamp())
          .select("dataset", "entity", "process_date", "metric", "value", "computed_at"))
    (df.write.format("delta").mode("overwrite")
     .option("replaceWhere", f"process_date = '{day}' AND entity = '{entity}'")
     .partitionBy("process_date").save(path))
