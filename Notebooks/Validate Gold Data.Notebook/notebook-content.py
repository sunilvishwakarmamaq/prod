# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "lakehouse": {
# META       "default_lakehouse": "e98afee4-110c-44d7-8603-545d191a61a8",
# META       "default_lakehouse_name": "lh_training_incubation",
# META       "default_lakehouse_workspace_id": "25c6dc7f-01ad-4e3d-a707-e1b8826ad356",
# META       "known_lakehouses": [
# META         {
# META           "id": "e98afee4-110c-44d7-8603-545d191a61a8"
# META         },
# META         {
# META           "id": "c701c810-3832-4a28-8b1a-4a257557e8d4"
# META         }
# META       ]
# META     }
# META   }
# META }

# MARKDOWN ********************

# # SSPOC - 05 - Validate Gold and Prepare Incubation
# Generated for the self-service POC. Inspect the transformations below before reuse.


# CELL ********************

import json
from notebookutils import mssparkutils
from pyspark.sql import functions as F

for schema in ("poc_gold", "self_serve"):
    spark.sql("CREATE SCHEMA IF NOT EXISTS " + schema)

SOURCE = 'abfss://f1968eb1-c6f9-48fe-96a7-05f3e7c9eca0@msit-onelake.dfs.fabric.microsoft.com/c701c810-3832-4a28-8b1a-4a257557e8d4/Tables'
def read(name):
    return spark.read.format("delta").load(SOURCE + "/" + name.replace(".", "/"))

detail = read("poc_gold.ss_sales_detail")
daily = read("poc_gold.ss_daily_channel_sales")
products = read("poc_gold.ss_product_performance")
inventory = read("poc_gold.ss_inventory_health")
source_sales = read("dbo.fact_sales_enriched")
source_inventory = read("dbo.fact_inventory_snapshot")
assert detail.count() == source_sales.count(), "Sales joins multiplied or dropped source rows."
assert inventory.count() == source_inventory.count(), "Inventory joins multiplied or dropped source rows."
sales_total = float(detail.agg(F.sum("SalesAmount")).first()[0])
for label, frame in (("daily", daily), ("products", products)):
    actual = float(frame.agg(F.sum("SalesAmount")).first()[0])
    assert abs(actual - sales_total) <= 0.02, f"{label} total {actual} does not match detail {sales_total}"
    assert int(frame.agg(F.sum("TotalQuantity")).first()[0]) == int(detail.agg(F.sum("Quantity")).first()[0]), "Quantity totals do not reconcile."
result = {"checksPassed": True, "salesTotal": sales_total,
    "tables": {name: frame.count() for name, frame in (
        ("ss_sales_detail", detail), ("ss_daily_channel_sales", daily),
        ("ss_product_performance", products), ("ss_inventory_health", inventory))},
    "sourceRows": {"fact_sales_enriched": source_sales.count(), "fact_inventory_snapshot": source_inventory.count()},
    "lineAmountVarianceRows": detail.filter(F.abs("LineAmountVariance") > 0.01).count(),
    "incubationSchemas": ["dbo", "poc_gold", "self_serve"]}
print(json.dumps(result))
mssparkutils.notebook.exit(json.dumps(result))

