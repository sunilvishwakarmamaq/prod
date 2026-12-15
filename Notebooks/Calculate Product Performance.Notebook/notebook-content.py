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

# # SSPOC - 03 - Product Performance and Revenue per Unit
# Generated for the self-service POC. Inspect the transformations below before reuse.


# CELL ********************

import json
from notebookutils import mssparkutils

TARGET = 'poc_gold.ss_product_performance'
OWNER = 'lh-training-selfserve-v1'
SQL = 'SELECT ProductKey, ProductName, ProductCategory,\n    COUNT(DISTINCT OrderKey) AS OrderCount, COUNT(*) AS SalesLineCount,\n    SUM(Quantity) AS TotalQuantity, SUM(SalesAmount) AS SalesAmount,\n    SUM(TaxAmount) AS TaxAmount, SUM(TotalAmount) AS TotalAmount,\n    CASE WHEN SUM(Quantity) <> 0\n         THEN ROUND(SUM(SalesAmount) / SUM(Quantity), 2)\n         ELSE NULL END AS RevenuePerUnit\nFROM poc_gold.ss_sales_detail\nGROUP BY ProductKey, ProductName, ProductCategory'
COLUMN_LINEAGE = {'ProductKey': {'expression': 'ProductKey', 'sources': ['poc_gold.ss_sales_detail.ProductKey']}, 'ProductName': {'expression': 'ProductName', 'sources': ['poc_gold.ss_sales_detail.ProductName']}, 'ProductCategory': {'expression': 'ProductCategory', 'sources': ['poc_gold.ss_sales_detail.ProductCategory']}, 'OrderCount': {'expression': 'COUNT(DISTINCT OrderKey) AS OrderCount', 'sources': ['poc_gold.ss_sales_detail.OrderKey']}, 'SalesLineCount': {'expression': 'COUNT(*) AS SalesLineCount', 'sources': []}, 'TotalQuantity': {'expression': 'SUM(Quantity) AS TotalQuantity', 'sources': ['poc_gold.ss_sales_detail.Quantity']}, 'SalesAmount': {'expression': 'SUM(SalesAmount) AS SalesAmount', 'sources': ['poc_gold.ss_sales_detail.SalesAmount']}, 'TaxAmount': {'expression': 'SUM(TaxAmount) AS TaxAmount', 'sources': ['poc_gold.ss_sales_detail.TaxAmount']}, 'TotalAmount': {'expression': 'SUM(TotalAmount) AS TotalAmount', 'sources': ['poc_gold.ss_sales_detail.TotalAmount']}, 'RevenuePerUnit': {'expression': 'CASE WHEN SUM(Quantity) <> 0 THEN ROUND(SUM(SalesAmount) / SUM(Quantity), 2) ELSE NULL END AS RevenuePerUnit', 'sources': ['poc_gold.ss_sales_detail.Quantity', 'poc_gold.ss_sales_detail.SalesAmount']}}

spark.sql('CREATE SCHEMA IF NOT EXISTS poc_gold')
if spark.catalog.tableExists(TARGET):
    properties = {row["key"]: row["value"] for row in spark.sql("SHOW TBLPROPERTIES " + TARGET).collect()}
    if properties.get("selfserve.owner") != OWNER:
        raise RuntimeError("Refusing to overwrite an existing table not owned by this POC.")

spark.sql("CREATE OR REPLACE TABLE " + TARGET + " USING DELTA "
          "TBLPROPERTIES ('selfserve.owner' = '" + OWNER + "') AS " + SQL)
for column, mapping in COLUMN_LINEAGE.items():
    comment = ("Expression: " + mapping["expression"] + "; Sources: "
               + ", ".join(mapping["sources"]) + "; Notebook: " + 'SSPOC - 03 - Product Performance and Revenue per Unit')
    spark.sql("ALTER TABLE " + TARGET + " ALTER COLUMN `" + column.replace("`", "``")
              + "` COMMENT '" + comment.replace("'", "''") + "'")
result = spark.table(TARGET)
output = {"table": TARGET, "rowCount": result.count(), "schema": result.schema.jsonValue(),
           "sql": SQL, "columnLineage": COLUMN_LINEAGE}
assert output["rowCount"] > 0, "The derived table is empty; investigate source data."
print(json.dumps(output))
mssparkutils.notebook.exit(json.dumps(output))

