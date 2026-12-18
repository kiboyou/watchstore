"""staging > curated : modèle propre (faits et dimensions) par MERGE idempotent.

Usage : spark-submit jobs/curated.py [--date YYYY-MM-DD]

fact_orders           dernier état connu de chaque commande créée le jour traité
fact_order_lines      une ligne par article commandé (lignes de l'événement order_created)
fact_stock_snapshots  une ligne par événement de stock
fact_shipments        une ligne par commande expédiée (événement shipment_created, topic shipments.v1)
dim_date              calendrier généré (réécrit à chaque passage, petit)
dim_warehouses, dim_products : extractions de référence (extract_reference.py)
Une table staging absente (entité jamais traitée) est signalée et sautée : le job ne tombe pas.

Entrées : staging/orders, staging/inventory, staging/shipments (partition process_date = --date), et
curated/fact_orders pour le délai d'expédition. Sorties : curated/<table> en Delta (faits partitionnés par
process_date, MERGE sur la clé naturelle : order_id, order_id + line_no, event_id), dim_date en overwrite ;
métrique curated vers la Pushgateway. Lancé par le cron à 01:10, après les quatre staging.
"""
import argparse
from datetime import date

from common import ZONES, push_success, spark
from delta.tables import DeltaTable
from pyspark.sql import Window
from pyspark.sql import functions as F

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]   # jour ISO 1 = lundi


def merge(s, df, path, keys, partition="process_date"):
    if not DeltaTable.isDeltaTable(s, path):
        df.write.format("delta").partitionBy(partition).save(path)
        return
    cond = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    DeltaTable.forPath(s, path).alias("t").merge(df.alias("s"), cond).whenMatchedUpdateAll().whenNotMatchedInsertAll().execute()


def latest(df, keys, order_col):
    """Une ligne par clé (la plus récente) : un MERGE refuse plusieurs lignes source pour une même cible."""
    w = Window.partitionBy(*keys).orderBy(F.col(order_col).desc(), F.col("event_id").desc())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


def dim_date(s, day: str):
    """Calendrier du 1er janvier (année traitée - 2) au 31 décembre (année traitée + 1)."""
    year = int(day[:4])
    d = F.col("date")
    iso_dow = ((F.dayofweek(d) + 5) % 7) + 1                       # dayofweek : 1 = dimanche ; ISO : 1 = lundi
    return (s.sql(f"SELECT explode(sequence(DATE'{year - 2}-01-01', DATE'{year + 1}-12-31', INTERVAL 1 DAY)) AS date")
            .select(F.date_format(d, "yyyyMMdd").cast("int").alias("date_key"), d,
                    F.year(d).alias("year"), F.quarter(d).alias("quarter"), F.month(d).alias("month"),
                    F.element_at(F.array(*[F.lit(m) for m in MOIS]), F.month(d)).alias("month_name"),
                    F.dayofmonth(d).alias("day_of_month"), iso_dow.alias("day_of_week"),
                    F.element_at(F.array(*[F.lit(j) for j in JOURS]), iso_dow).alias("day_name"),
                    F.weekofyear(d).alias("iso_week"),
                    (iso_dow >= 6).alias("is_weekend"),
                    # Black Friday : vendredi qui suit le 4e jeudi de novembre, donc un vendredi du 23 au 29 novembre
                    ((F.month(d) == 11) & (iso_dow == 5) & F.dayofmonth(d).between(23, 29)).alias("is_black_friday")))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    a = ap.parse_args()
    s = spark("curated")
    cur = lambda t: f"{ZONES['curated']}/{t}"  # noqa: E731
    counts = {}

    def stg(entity):
        path = f"{ZONES['staging']}/{entity}"
        if not DeltaTable.isDeltaTable(s, path):
            print(f"{path} absent (staging.py {entity} jamais lancé) : tables dépendantes sautées")
            return None
        return s.read.format("delta").load(path).where(F.col("process_date") == a.date)

    # fact_orders et fact_order_lines
    orders = stg("orders")
    if orders is not None:
        created = orders.where("event_type = 'order_created'")
        last_status = (orders.where("status IS NOT NULL").groupBy("order_id")
                       .agg(F.max_by("status", "event_time").alias("status")))
        fact_orders = (latest(created, ["order_id"], "event_time")
                       .select("order_id", "customer_key", "total_cents", F.col("event_time").alias("created_at"), "process_date")
                       .join(last_status, "order_id", "left"))
        merge(s, fact_orders, cur("fact_orders"), ["order_id"])

        if "lines" in orders.columns:          # colonne ajoutée au staging : absente des partitions plus anciennes
            lines = (latest(created, ["order_id"], "event_time")
                     .select("order_id", F.col("event_time").alias("order_created_at"), "process_date",
                             F.posexplode("lines").alias("pos", "line"))
                     .select("order_id", (F.col("pos") + 1).alias("line_no"), "line.product_id", "line.quantity",
                             "line.unit_price_cents", (F.col("line.quantity") * F.col("line.unit_price_cents")).alias("line_total_cents"),
                             "order_created_at", "process_date"))
            merge(s, lines, cur("fact_order_lines"), ["order_id", "line_no"])
            counts["order_lines"] = lines.count()
        counts["orders"] = fact_orders.count()

    # fact_stock_snapshots : une ligne par événement de stock
    inventory = stg("inventory")
    if inventory is not None:
        merge(s, inventory, cur("fact_stock_snapshots"), ["event_id"])
        counts["stock_snapshots"] = inventory.count()

    # fact_shipments : une ligne par commande expédiée, avec le délai depuis la création de la commande.
    # Sans aucun événement (topic encore vide), la table est créée vide : les lectures en aval fonctionnent.
    shipments = stg("shipments")
    if shipments is not None:
        ship = latest(shipments, ["order_id"], "shipped_at").select(
            "order_id", "event_id", "order_ref", "customer_key", "destination_country", "shipped_at",
            F.when(F.col("lines").isNull(), 0).otherwise(F.size("lines")).alias("line_count"),   # size(null) vaut -1
            F.coalesce(F.aggregate("lines", F.lit(0), lambda acc, ln: acc + F.coalesce(ln["quantity"], F.lit(0))), F.lit(0)).alias("units"),
            "process_date")
        if DeltaTable.isDeltaTable(s, cur("fact_orders")):
            created_at = s.read.format("delta").load(cur("fact_orders")).select("order_id", F.col("created_at").alias("order_created_at"))
            ship = ship.join(created_at, "order_id", "left")
        else:
            ship = ship.withColumn("order_created_at", F.lit(None).cast("timestamp"))
        ship = ship.withColumn("hours_to_ship", F.round(
            (F.unix_timestamp("shipped_at") - F.unix_timestamp("order_created_at")) / 3600, 2))
        merge(s, ship, cur("fact_shipments"), ["order_id"])
        counts["shipments"] = ship.count()

    # dim_date : calendrier généré, réécrit en entier (idempotent)
    dates = dim_date(s, a.date)
    dates.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(cur("dim_date"))
    counts["dates"] = dates.count()

    push_success("curated", counts)
    print(f"curated {a.date} : {counts}")


if __name__ == "__main__":
    main()
