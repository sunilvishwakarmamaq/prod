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

# # SSPOC - 02 - Daily Channel and Region Summary
# Generated for the self-service POC. Inspect the transformations below before reuse.


# CELL ********************

import json
from notebookutils import mssparkutils

TARGET = 'poc_gold.ss_daily_channel_sales'
OWNER = 'lh-training-selfserve-v1'
SQL = 'SELECT d.FullDate, d.YearMonth, s.ChannelName, s.Region,\n    COUNT(*) AS SalesLineCount, SUM(s.Quantity) AS TotalQuantity,\n    SUM(s.SalesAmount) AS SalesAmount,\n    SUM(s.TaxAmount) AS TaxAmount,\n    SUM(s.TotalAmount) AS TotalAmount,\n    CASE WHEN SUM(s.SalesAmount) <> 0\n         THEN ROUND(SUM(s.TaxAmount) / SUM(s.SalesAmount), 6)\n         ELSE NULL END AS EffectiveTaxRate\nFROM poc_gold.ss_sales_detail AS s\nLEFT JOIN dbo.dim_date AS d ON s.DateKey = d.DateKey\nGROUP BY d.FullDate, d.YearMonth, s.ChannelName, s.Region'
COLUMN_LINEAGE = {'FullDate': {'expression': 'd.FullDate', 'sources': ['dbo.dim_date.FullDate']}, 'YearMonth': {'expression': 'd.YearMonth', 'sources': ['dbo.dim_date.YearMonth']}, 'ChannelName': {'expression': 's.ChannelName', 'sources': ['poc_gold.ss_sales_detail.ChannelName']}, 'Region': {'expression': 's.Region', 'sources': ['poc_gold.ss_sales_detail.Region']}, 'SalesLineCount': {'expression': 'COUNT(*) AS SalesLineCount', 'sources': []}, 'TotalQuantity': {'expression': 'SUM(s.Quantity) AS TotalQuantity', 'sources': ['poc_gold.ss_sales_detail.Quantity']}, 'SalesAmount': {'expression': 'SUM(s.SalesAmount) AS SalesAmount', 'sources': ['poc_gold.ss_sales_detail.SalesAmount']}, 'TaxAmount': {'expression': 'SUM(s.TaxAmount) AS TaxAmount', 'sources': ['poc_gold.ss_sales_detail.TaxAmount']}, 'TotalAmount': {'expression': 'SUM(s.TotalAmount) AS TotalAmount', 'sources': ['poc_gold.ss_sales_detail.TotalAmount']}, 'EffectiveTaxRate': {'expression': 'CASE WHEN SUM(s.SalesAmount) <> 0 THEN ROUND(SUM(s.TaxAmount) / SUM(s.SalesAmount), 6) ELSE NULL END AS EffectiveTaxRate', 'sources': ['poc_gold.ss_sales_detail.SalesAmount', 'poc_gold.ss_sales_detail.TaxAmount']}}

spark.sql('CREATE SCHEMA IF NOT EXISTS poc_gold')
if spark.catalog.tableExists(TARGET):
    properties = {row["key"]: row["value"] for row in spark.sql("SHOW TBLPROPERTIES " + TARGET).collect()}
    if properties.get("selfserve.owner") != OWNER:
        raise RuntimeError("Refusing to overwrite an existing table not owned by this POC.")

spark.sql("CREATE OR REPLACE TABLE " + TARGET + " USING DELTA "
          "TBLPROPERTIES ('selfserve.owner' = '" + OWNER + "') AS " + SQL)
for column, mapping in COLUMN_LINEAGE.items():
    comment = ("Expression: " + mapping["expression"] + "; Sources: "
               + ", ".join(mapping["sources"]) + "; Notebook: " + 'SSPOC - 02 - Daily Channel and Region Summary')
    spark.sql("ALTER TABLE " + TARGET + " ALTER COLUMN `" + column.replace("`", "``")
              + "` COMMENT '" + comment.replace("'", "''") + "'")
result = spark.table(TARGET)
output = {"table": TARGET, "rowCount": result.count(), "schema": result.schema.jsonValue(),
           "sql": SQL, "columnLineage": COLUMN_LINEAGE}
assert output["rowCount"] > 0, "The derived table is empty; investigate source data."
print(json.dumps(output))
mssparkutils.notebook.exit(json.dumps(output))

