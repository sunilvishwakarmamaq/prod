# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "lakehouse": {
# META       "default_lakehouse": "c701c810-3832-4a28-8b1a-4a257557e8d4",
# META       "default_lakehouse_name": "lh_training",
# META       "default_lakehouse_workspace_id": "f1968eb1-c6f9-48fe-96a7-05f3e7c9eca0",
# META       "known_lakehouses": [
# META         {
# META           "id": "c701c810-3832-4a28-8b1a-4a257557e8d4"
# META         }
# META       ]
# META     }
# META   }
# META }

# MARKDOWN ********************

# # SSPOC - 04 - Inventory Availability and Reorder Logic
# Generated for the self-service POC. Inspect the transformations below before reuse.


# CELL ********************

import json
from notebookutils import mssparkutils

TARGET = 'poc_gold.ss_inventory_health'
OWNER = 'lh-training-selfserve-v1'
SQL = "SELECT i.DateKey, d.FullDate, i.ProductKey, p.ProductName, p.ProductCategory,\n    i.StoreKey, s.StoreName, s.Region, i.OnHandQty, i.ReservedQty, i.OnOrderQty,\n    i.ReorderLevel, i.UnitCost,\n    (i.OnHandQty - i.ReservedQty) AS AvailableQuantity,\n    ROUND(i.OnHandQty * i.UnitCost, 2) AS CalculatedInventoryValue,\n    CASE WHEN (i.OnHandQty - i.ReservedQty + i.OnOrderQty) < i.ReorderLevel\n         THEN 'Reorder' ELSE 'Sufficient' END AS ReorderStatus\nFROM dbo.fact_inventory_snapshot AS i\nLEFT JOIN dbo.dim_product AS p ON i.ProductKey = p.ProductKey\nLEFT JOIN dbo.dim_store AS s ON i.StoreKey = s.StoreKey\nLEFT JOIN dbo.dim_date AS d ON i.DateKey = d.DateKey"
COLUMN_LINEAGE = {'DateKey': {'expression': 'i.DateKey', 'sources': ['dbo.fact_inventory_snapshot.DateKey']}, 'FullDate': {'expression': 'd.FullDate', 'sources': ['dbo.dim_date.FullDate']}, 'ProductKey': {'expression': 'i.ProductKey', 'sources': ['dbo.fact_inventory_snapshot.ProductKey']}, 'ProductName': {'expression': 'p.ProductName', 'sources': ['dbo.dim_product.ProductName']}, 'ProductCategory': {'expression': 'p.ProductCategory', 'sources': ['dbo.dim_product.ProductCategory']}, 'StoreKey': {'expression': 'i.StoreKey', 'sources': ['dbo.fact_inventory_snapshot.StoreKey']}, 'StoreName': {'expression': 's.StoreName', 'sources': ['dbo.dim_store.StoreName']}, 'Region': {'expression': 's.Region', 'sources': ['dbo.dim_store.Region']}, 'OnHandQty': {'expression': 'i.OnHandQty', 'sources': ['dbo.fact_inventory_snapshot.OnHandQty']}, 'ReservedQty': {'expression': 'i.ReservedQty', 'sources': ['dbo.fact_inventory_snapshot.ReservedQty']}, 'OnOrderQty': {'expression': 'i.OnOrderQty', 'sources': ['dbo.fact_inventory_snapshot.OnOrderQty']}, 'ReorderLevel': {'expression': 'i.ReorderLevel', 'sources': ['dbo.fact_inventory_snapshot.ReorderLevel']}, 'UnitCost': {'expression': 'i.UnitCost', 'sources': ['dbo.fact_inventory_snapshot.UnitCost']}, 'AvailableQuantity': {'expression': '(i.OnHandQty - i.ReservedQty) AS AvailableQuantity', 'sources': ['dbo.fact_inventory_snapshot.OnHandQty', 'dbo.fact_inventory_snapshot.ReservedQty']}, 'CalculatedInventoryValue': {'expression': 'ROUND(i.OnHandQty * i.UnitCost, 2) AS CalculatedInventoryValue', 'sources': ['dbo.fact_inventory_snapshot.OnHandQty', 'dbo.fact_inventory_snapshot.UnitCost']}, 'ReorderStatus': {'expression': "CASE WHEN (i.OnHandQty - i.ReservedQty + i.OnOrderQty) < i.ReorderLevel THEN 'Reorder' ELSE 'Sufficient' END AS ReorderStatus", 'sources': ['dbo.fact_inventory_snapshot.OnHandQty', 'dbo.fact_inventory_snapshot.OnOrderQty', 'dbo.fact_inventory_snapshot.ReorderLevel', 'dbo.fact_inventory_snapshot.ReservedQty']}}

spark.sql("CREATE SCHEMA IF NOT EXISTS poc_gold")
if spark.catalog.tableExists(TARGET):
    properties = {row["key"]: row["value"] for row in spark.sql("SHOW TBLPROPERTIES " + TARGET).collect()}
    if properties.get("selfserve.owner") != OWNER:
        raise RuntimeError("Refusing to overwrite an existing table not owned by this POC.")

spark.sql("CREATE OR REPLACE TABLE " + TARGET + " USING DELTA "
          "TBLPROPERTIES ('selfserve.owner' = '" + OWNER + "') AS " + SQL)
for column, mapping in COLUMN_LINEAGE.items():
    comment = ("Expression: " + mapping["expression"] + "; Sources: "
               + ", ".join(mapping["sources"]) + "; Notebook: " + 'SSPOC - 04 - Inventory Availability and Reorder Logic')
    spark.sql("ALTER TABLE " + TARGET + " ALTER COLUMN `" + column.replace("`", "``")
              + "` COMMENT '" + comment.replace("'", "''") + "'")
result = spark.table(TARGET)
output = {"table": TARGET, "rowCount": result.count(), "schema": result.schema.jsonValue(),
           "sql": SQL, "columnLineage": COLUMN_LINEAGE}
assert output["rowCount"] > 0, "The derived table is empty; investigate source data."
print(json.dumps(output))
mssparkutils.notebook.exit(json.dumps(output))

