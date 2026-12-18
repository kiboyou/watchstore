"""curated > consumption : tables prêtes pour l'API et les analystes.

warehouse_fill_rate : unités / capacité par entrepôt et par jour, statut au-dessus de 90 %.
daily_sales : ventes payées du jour.

Entrées : curated/fact_stock_snapshots (dernier instantané par entrepôt et produit dans la journée) et
curated/fact_orders (commandes du jour au statut « paid »), filtrés sur process_date = --date.
Sorties : consumption/warehouse_fill_rate (units, capacity, fill_pct, status) et consumption/daily_sales
(orders, revenue_cents), Delta partitionné par day, réécriture de la journée (replaceWhere) : idempotent.
Seuil saturation_proche : THRESHOLD_PCT = 90 (même règle que le job temps réel warehouse_fill). Cron 01:40.
"""
import argparse
from datetime import date

from common import ZONES, push_success, spark
from pyspark.sql import Window
from pyspark.sql import functions as F

THRESHOLD_PCT = 90


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    a = ap.parse_args()
    s = spark("consumption")
    cur = lambda t: s.read.format("delta").load(f"{ZONES['curated']}/{t}")  # noqa: E731

    snaps = cur("fact_stock_snapshots").where(F.col("process_date") == a.date)
    last = Window.partitionBy("warehouse_id", "product_id").orderBy(F.col("snapshot_time").desc())
    fill = (snaps.withColumn("rn", F.row_number().over(last)).where("rn = 1")
            .groupBy("warehouse_id").agg(F.sum("on_hand").alias("units"), F.max("capacity_units").alias("capacity"))
            .withColumn("fill_pct", F.round(100 * F.col("units") / F.col("capacity"), 2))
            .withColumn("status", F.when(F.col("fill_pct") >= THRESHOLD_PCT, "saturation_proche").otherwise("normal"))
            .withColumn("day", F.lit(a.date).cast("date")))
    (fill.write.format("delta").mode("overwrite").option("replaceWhere", f"day = '{a.date}'")
     .partitionBy("day").save(f"{ZONES['consumption']}/warehouse_fill_rate"))

    # Ventes payées du jour. La ventilation par marque (jointure curated.fact_order_lines x dim_products)
    # est la prochaine étape : fact_order_lines est alimentée par curated.py.
    orders = cur("fact_orders").where((F.col("process_date") == a.date) & (F.col("status") == "paid"))
    sales = (orders.agg(F.count("*").alias("orders"), F.sum("total_cents").alias("revenue_cents"))
             .withColumn("day", F.lit(a.date).cast("date")))
    (sales.write.format("delta").mode("overwrite").option("replaceWhere", f"day = '{a.date}'")
     .partitionBy("day").save(f"{ZONES['consumption']}/daily_sales"))
    push_success("consumption")


if __name__ == "__main__":
    main()
