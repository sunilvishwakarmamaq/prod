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

# # SSPOC - 01 - Sales Detail and Calculated Columns
# Generated for the self-service POC. Inspect the transformations below before reuse.


# CELL ********************

import json
from notebookutils import mssparkutils

TARGET = 'poc_gold.ss_sales_detail'
OWNER = 'lh-training-selfserve-v1'
SQL = 'SELECT f.FactSalesKey, f.CustomerKey, f.ProductKey, f.DateKey, f.OrderKey,\n    f.StoreKey, f.ChannelKey, p.ProductName, p.ProductCategory, c.ChannelName, s.Region,\n    f.Quantity, f.UnitPrice, f.SalesAmount, f.TaxAmount, f.TotalAmount,\n    ROUND(f.TotalAmount - f.TaxAmount, 2) AS SalesBeforeTax,\n    ROUND(f.Quantity * f.UnitPrice, 2) AS CalculatedLineAmount,\n    ROUND(f.SalesAmount - (f.Quantity * f.UnitPrice), 2) AS LineAmountVariance\nFROM dbo.fact_sales_enriched AS f\nLEFT JOIN dbo.dim_product AS p ON f.ProductKey = p.ProductKey\nLEFT JOIN dbo.dim_channel AS c ON f.ChannelKey = c.ChannelKey\nLEFT JOIN dbo.dim_store AS s ON f.StoreKey = s.StoreKey'
COLUMN_LINEAGE = {'FactSalesKey': {'expression': 'f.FactSalesKey', 'sources': ['dbo.fact_sales_enriched.FactSalesKey']}, 'CustomerKey': {'expression': 'f.CustomerKey', 'sources': ['dbo.fact_sales_enriched.CustomerKey']}, 'ProductKey': {'expression': 'f.ProductKey', 'sources': ['dbo.fact_sales_enriched.ProductKey']}, 'DateKey': {'expression': 'f.DateKey', 'sources': ['dbo.fact_sales_enriched.DateKey']}, 'OrderKey': {'expression': 'f.OrderKey', 'sources': ['dbo.fact_sales_enriched.OrderKey']}, 'StoreKey': {'expression': 'f.StoreKey', 'sources': ['dbo.fact_sales_enriched.StoreKey']}, 'ChannelKey': {'expression': 'f.ChannelKey', 'sources': ['dbo.fact_sales_enriched.ChannelKey']}, 'ProductName': {'expression': 'p.ProductName', 'sources': ['dbo.dim_product.ProductName']}, 'ProductCategory': {'expression': 'p.ProductCategory', 'sources': ['dbo.dim_product.ProductCategory']}, 'ChannelName': {'expression': 'c.ChannelName', 'sources': ['dbo.dim_channel.ChannelName']}, 'Region': {'expression': 's.Region', 'sources': ['dbo.dim_store.Region']}, 'Quantity': {'expression': 'f.Quantity', 'sources': ['dbo.fact_sales_enriched.Quantity']}, 'UnitPrice': {'expression': 'f.UnitPrice', 'sources': ['dbo.fact_sales_enriched.UnitPrice']}, 'SalesAmount': {'expression': 'f.SalesAmount', 'sources': ['dbo.fact_sales_enriched.SalesAmount']}, 'TaxAmount': {'expression': 'f.TaxAmount', 'sources': ['dbo.fact_sales_enriched.TaxAmount']}, 'TotalAmount': {'expression': 'f.TotalAmount', 'sources': ['dbo.fact_sales_enriched.TotalAmount']}, 'SalesBeforeTax': {'expression': 'ROUND(f.TotalAmount - f.TaxAmount, 2) AS SalesBeforeTax', 'sources': ['dbo.fact_sales_enriched.TaxAmount', 'dbo.fact_sales_enriched.TotalAmount']}, 'CalculatedLineAmount': {'expression': 'ROUND(f.Quantity * f.UnitPrice, 2) AS CalculatedLineAmount', 'sources': ['dbo.fact_sales_enriched.Quantity', 'dbo.fact_sales_enriched.UnitPrice']}, 'LineAmountVariance': {'expression': 'ROUND(f.SalesAmount - (f.Quantity * f.UnitPrice), 2) AS LineAmountVariance', 'sources': ['dbo.fact_sales_enriched.Quantity', 'dbo.fact_sales_enriched.SalesAmount', 'dbo.fact_sales_enriched.UnitPrice']}}

spark.sql("CREATE SCHEMA IF NOT EXISTS poc_gold")
if spark.catalog.tableExists(TARGET):
    properties = {row["key"]: row["value"] for row in spark.sql("SHOW TBLPROPERTIES " + TARGET).collect()}
    if properties.get("selfserve.owner") != OWNER:
        raise RuntimeError("Refusing to overwrite an existing table not owned by this POC.")

spark.sql("CREATE OR REPLACE TABLE " + TARGET + " USING DELTA "
          "TBLPROPERTIES ('selfserve.owner' = '" + OWNER + "') AS " + SQL)
for column, mapping in COLUMN_LINEAGE.items():
    comment = ("Expression: " + mapping["expression"] + "; Sources: "
               + ", ".join(mapping["sources"]) + "; Notebook: " + 'SSPOC - 01 - Sales Detail and Calculated Columns')
    spark.sql("ALTER TABLE " + TARGET + " ALTER COLUMN `" + column.replace("`", "``")
              + "` COMMENT '" + comment.replace("'", "''") + "'")
result = spark.table(TARGET)
output = {"table": TARGET, "rowCount": result.count(), "schema": result.schema.jsonValue(),
           "sql": SQL, "columnLineage": COLUMN_LINEAGE}
assert output["rowCount"] > 0, "The derived table is empty; investigate source data."
print(json.dumps(output))
mssparkutils.notebook.exit(json.dumps(output))


# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
