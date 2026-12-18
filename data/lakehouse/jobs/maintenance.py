"""Batch nocturne : compaction des petits fichiers créés par le streaming (OPTIMIZE) puis VACUUM (ADR-005).

Tables traitées (TABLES) : toutes les tables Delta écrites par les jobs du lake, dérivées des listes des jobs
pour ne pas diverger :
- raw : un topic de raw_ingest.TOPICS (orders, payments, inventory, shipments, clickstream, catalog, audit, alerts) ;
- staging et quarantine : une entité de staging.DATASETS (orders, inventory, payments, shipments), plus
  quarantine/dim_products (rejets de extract_reference.py) ;
- curated : fact_orders, fact_order_lines, fact_stock_snapshots, fact_shipments, dim_date, dim_warehouses, dim_products ;
- consumption : warehouse_fill_rate, daily_sales, quality_report.
Toutes les tables de conf/catalog.yaml en font partie (vérifié par tests/test_maintenance.py). Une table absente
(jamais écrite) est sautée. VACUUM 168 h : les fichiers de plus de 7 jours non référencés sont supprimés, ce qui
borne le time travel (RESTORE possible seulement vers une version dont les fichiers existent encore). Cron 03:30.
Métrique maintenance {tables: nombre de tables traitées} vers la Pushgateway.
"""
from common import ZONES, push_success, spark
from delta.tables import DeltaTable
from raw_ingest import TOPICS
from staging import DATASETS as STAGING_ENTITIES

CURATED = ("fact_orders", "fact_order_lines", "fact_stock_snapshots", "fact_shipments",
           "dim_date", "dim_warehouses", "dim_products")
CONSUMPTION = ("warehouse_fill_rate", "daily_sales", "quality_report")

TABLES = ([f"{ZONES['raw']}/kafka/watchstore.{t}.v1" for t in TOPICS]
          + [f"{ZONES[z]}/{e}" for z in ("staging", "quarantine") for e in sorted(STAGING_ENTITIES)]
          + [f"{ZONES['quarantine']}/dim_products"]
          + [f"{ZONES['curated']}/{t}" for t in CURATED]
          + [f"{ZONES['consumption']}/{t}" for t in CONSUMPTION])


def main() -> None:
    s = spark("maintenance")
    done = 0
    for path in TABLES:
        if DeltaTable.isDeltaTable(s, path):
            t = DeltaTable.forPath(s, path)
            t.optimize().executeCompaction()
            t.vacuum(168)   # 7 jours d'historique gardés pour le time travel
            done += 1
    push_success("maintenance", {"tables": done})


if __name__ == "__main__":
    main()
