# ---
# jupyter:
#   jupytext:
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#       jupytext_version: 1.19.1
#   kernelspec:
#     display_name: Python 3 (ipykernel)
#     language: python
#     name: python3
# ---

# %% [markdown]
# # ETL — 1C Company Forecast
#
#
# ## Arquitectura: Bronze → Silver → Gold (Medallion Architecture)
#
#

# %%
# %pip install -r ../requirements.txt -q

# %% [markdown]
# ## 0. Configuración y librerías

# %% [markdown]
# ### Descarga de archivos Kaggle
#
# En terminal:
#
# ```bash
# # Token Kaggle
# export KAGGLE_API_TOKEN=KGAT_xxxxxxxxxxxxxxxx
#
# # Descarga de archivos
# pip install kaggle -q
# kaggle datasets download -d ndarshan2797/english-converted-datasets -p data/raw/ --unzip
#
# ```

# %%
# Configuración
import yaml
import boto3
import pandas as pd
import numpy as np
import awswrangler as wr

# Configuración desde config.yaml
with open("../config.yaml") as f:
    CFG = yaml.safe_load(f)

# Constantes
BUCKET          = CFG["aws"]["s3_bucket"]
BRONZE_PATH     = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['bronze']}"
SILVER_PATH     = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['silver']}"
GOLD_PATH       = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['gold']}"
BRONZE_DB       = CFG["aws"]["glue"]["bronze_db"]
SILVER_DB       = CFG["aws"]["glue"]["silver_db"]
GOLD_DB         = CFG["aws"]["glue"]["gold_db"]
RAW             = CFG["etl"]["raw_files"]
VALIDATION      = CFG["etl"]["validation"]

print(f"Config cargada — bucket: {BUCKET}")
print(f"  Bronze : {BRONZE_PATH}")
print(f"  Silver : {SILVER_PATH}")
print(f"  Gold   : {GOLD_PATH}")

# %% [markdown]
# ## 1. Extract 
#
#

# %%
import os
os.chdir("..")   
print(os.getcwd())  

# %%
df_sales_raw        = pd.read_csv(RAW["sales_train"])
df_items_raw        = pd.read_csv(RAW["items"])
df_categories_raw   = pd.read_csv(RAW["item_categories"])
df_shops_raw        = pd.read_csv(RAW["shops"])
df_test_raw         = pd.read_csv(RAW["test"])

print("Archivos descargados:")
print(f"  sales_train     : {df_sales_raw.shape}")
print(f"  items           : {df_items_raw.shape}")
print(f"  item_categories : {df_categories_raw.shape}")
print(f"  shops           : {df_shops_raw.shape}")
print(f"  test            : {df_test_raw.shape}")

# %% [markdown]
# ### Exploración de sales_train

# %%
df_sales_raw.head(5)

# %%
df_sales_raw.dtypes

# %%
# Comportamiento de target
print("item_cnt_day — estadísticas:")
print(df_sales_raw["item_cnt_day"].describe())
print(f"\n Valores negativos: {(df_sales_raw['item_cnt_day'] < 0).sum():,}")

# %%
df_shops_raw.head()

# %%
df_items_raw.head()

# %%
df_categories_raw.head()

# %% [markdown]
# ## 2. Bronze — Datos crudos a S3
#
# Subimos los datos sin transformar a la capa Bronze.
# Usamos Parquet 
#
# `mode="overwrite"` para garantizar idempotencia

# %%
# Crear bases de datos en Glue si no existen
wr.catalog.create_database(name=BRONZE_DB, exist_ok=True)
wr.catalog.create_database(name=SILVER_DB, exist_ok=True)
wr.catalog.create_database(name=GOLD_DB,   exist_ok=True)
print("Bases de datos Glue creadas")

# %%
def load_bronze(df: pd.DataFrame, table_name: str) -> None:
    """Sube un DataFrame a la capa Bronze en S3 y registra en Glue.

    Args:
        df: DataFrame con los datos crudos.
    """
    wr.s3.to_parquet(
        df       = df,
        path     = f"{BRONZE_PATH}/{table_name}/",
        dataset  = True,
        database = BRONZE_DB,
        table    = table_name,
        mode     = "overwrite",
    )
    print(f"✓ Bronze/{table_name}: {len(df):,} filas → {BRONZE_PATH}/{table_name}/")


load_bronze(df_sales_raw,      "sales_train")
del df_sales_raw
load_bronze(df_items_raw,      "items")
del df_items_raw
load_bronze(df_categories_raw, "item_categories")
del df_categories_raw
load_bronze(df_shops_raw,      "shops")
del df_shops_raw
load_bronze(df_test_raw,       "test")
del df_test_raw 

# %% [markdown]
# ## 3. Silver

# %% [markdown]
# ### 3.a shops — Tabla de dimensión de tiendas

# %%
df_shops_raw = wr.athena.read_sql_query(
    f"SELECT * FROM {BRONZE_DB}.shops",
    database=BRONZE_DB, ctas_approach=False,
)

df_shops_silver = (
    df_shops_raw
    .rename(columns=str.lower)
    .assign(shop_name = lambda df_: df_["shop_name"].str.strip())
    [["shop_id", "shop_name"]]
)

assert len(df_shops_silver) > 0,                                       "shops está vacío"
assert df_shops_silver["shop_id"].notna().all(),                       "shop_id tiene nulos"
assert df_shops_silver["shop_id"].nunique() == len(df_shops_silver),   "shop_id tiene duplicados"

print(f"✓ shops silver: {len(df_shops_silver)} tiendas")
del df_shops_raw

# %% [markdown]
# ### 3.b item_categories — Categorías de productos
#
# - Crea una nueva columna con la categoría general.

# %%
df_categories_raw = wr.athena.read_sql_query(
    f"SELECT * FROM {BRONZE_DB}.item_categories",
    database=BRONZE_DB, ctas_approach=False,
)

df_categories_silver = (
    df_categories_raw
    .rename(columns=str.lower)
    .assign(
        general_category = lambda df_: df_["item_category_name"]
                                        .str.split(" - ")
                                        .str[0]
                                        .str.strip(),
    )
    [["item_category_id", "item_category_name", "general_category"]]
)

assert len(df_categories_silver) > 0,                                          "categories está vacío"
assert df_categories_silver["item_category_id"].notna().all(),                 "item_category_id tiene nulos"
assert df_categories_silver["item_category_id"].nunique() == len(df_categories_silver), "duplicados"

print(f"✓ item_categories silver: {len(df_categories_silver)} categorías | {df_categories_silver['general_category'].nunique()} categorías generales")
del df_categories_raw

# %% [markdown]
# ### 3.c items — Catálogo de productos
#
# - Hace un join con items_categorías para incluir la columna general_category
#

# %%
df_items_raw = wr.athena.read_sql_query(
    f"SELECT * FROM {BRONZE_DB}.items",
    database=BRONZE_DB, ctas_approach=False,
)

df_items_silver = (
    df_items_raw
    .rename(columns=str.lower)
    .rename(columns={"category_id": "item_category_id"})
    .merge(
        df_categories_silver[["item_category_id", "item_category_name", "general_category"]],
        on  = "item_category_id",
        how = "left",
    )
    .assign(item_name = lambda df_: df_["item_name"].str.strip())
    [["item_id", "item_name", "item_category_id", "item_category_name", "general_category"]]
)

assert len(df_items_silver) > 0,                                    "items está vacío"
assert df_items_silver["item_id"].notna().all(),                    "item_id tiene nulos"
assert df_items_silver["item_id"].nunique() == len(df_items_silver),"item_id tiene duplicados"
assert df_items_silver["item_category_name"].notna().all(),         "join con categorías falló"

print(f"✓ items silver: {len(df_items_silver):,} productos | {df_items_silver['item_category_id'].nunique()} categorías")
del df_items_raw

# %% [markdown]
# ### 3.d sales_train 
#
# - Ajustar formato de fecha la columna date
# - Agregar columnas year y month para particionamiento
# - Filtra precios negativos
# - Conserva `item_cnt_day` negativos (devoluciones)

# %%
df_sales_raw = wr.athena.read_sql_query(
    f"SELECT * FROM {BRONZE_DB}.sales_train",
    database=BRONZE_DB, ctas_approach=False,
)

df_sales_silver = (
    df_sales_raw
    .rename(columns=str.lower)
    .assign(
        date         = lambda df_: pd.to_datetime(df_["date"], format="%d.%m.%Y"),
        year         = lambda df_: df_["date"].dt.year.astype("Int64"),
        month        = lambda df_: df_["date"].dt.month.astype("Int64"),
        item_price   = lambda df_: df_["item_price"].clip(lower=0.0),
        item_cnt_day = lambda df_: df_["item_cnt_day"].clip(
            lower=VALIDATION["item_cnt_day_min"],
            upper=VALIDATION["item_cnt_day_max"],
        ),
    )
    .dropna(subset=["date"])
    [["date", "year", "month", "date_block_num",
      "shop_id", "item_id", "item_price", "item_cnt_day"]]
)

assert len(df_sales_silver) > 0,                          "sales_train está vacío"
assert df_sales_silver["date"].notna().all(),             "hay fechas nulas"
assert df_sales_silver["item_price"].min() >= 0,          "hay precios negativos"
assert df_sales_silver["shop_id"].notna().all(),           "shop_id tiene nulos"
assert df_sales_silver["item_id"].notna().all(),           "item_id tiene nulos"
assert df_sales_silver["date_block_num"].between(
    VALIDATION["date_block_num_min"],
    VALIDATION["date_block_num_max"],
).all(),                                                  "date_block_num fuera de rango"

print(f"✓ sales_train silver: {len(df_sales_silver):,} filas")
print(f"  Rango: {df_sales_silver['date'].min().date()} → {df_sales_silver['date'].max().date()}")
print(f"  Tiendas: {df_sales_silver['shop_id'].nunique()} | Productos: {df_sales_silver['item_id'].nunique():,}")
del df_sales_raw


# %% [markdown]
# ### Load Silver a S3

# %% editable=true slideshow={"slide_type": ""}
def load_silver(df: pd.DataFrame, table_name: str, partition_cols: list = None) -> None:
    mode = "overwrite_partitions" if partition_cols else "overwrite"
    wr.s3.to_parquet(
        df             = df,
        path           = f"{SILVER_PATH}/{table_name}/",
        dataset        = True,
        database       = SILVER_DB,
        table          = table_name,
        partition_cols = partition_cols,
        compression    = "snappy",
        mode           = mode,
    )
    suffix = f" (part. {partition_cols})" if partition_cols else ""
    print(f"✓ Silver/{table_name}: {len(df):,} filas{suffix}")

load_silver(df_shops_silver,      "shops")
del df_shops_silver

load_silver(df_categories_silver, "item_categories")
del df_categories_silver

load_silver(df_items_silver,      "items")
del df_items_silver

load_silver(df_sales_silver,      "sales_train", partition_cols=["year", "month"])
del df_sales_silver

# %% [markdown]
# ## 4. Gold - Ventas mensuales
#
# - Información mensual
# - Target item_cnt_month=sum (item_cnt por mes)

# %%
# Idempotencia
wr.catalog.delete_table_if_exists(database=GOLD_DB, table="sales_monthly")
wr.s3.delete_objects(f"{GOLD_PATH}/sales_monthly/") 
wr.catalog.create_database(name=GOLD_DB, exist_ok=True)

# %%
QUERY_GOLD_SALES = f"""
CREATE TABLE {GOLD_DB}.sales_monthly
WITH (
    format            = 'PARQUET',
    write_compression = 'SNAPPY',
    external_location = '{GOLD_PATH}/sales_monthly/',
    partitioned_by    = ARRAY['date_block_num']
) AS (
    SELECT
        s.shop_id,
        s.item_id,
        CAST(MIN(YEAR(s.date)) AS INTEGER)           AS year,
        CAST(MIN(MONTH(s.date)) AS INTEGER)          AS month,
        ROUND(SUM(s.item_cnt_day), 2)                AS item_cnt_month,
        ROUND(SUM(s.item_price * s.item_cnt_day), 2) AS revenue_month,
        ROUND(AVG(s.item_price), 2)                  AS avg_price,
        COUNT(DISTINCT s.date)                       AS days_with_sales,
        s.date_block_num
    FROM {SILVER_DB}.sales_train s
    GROUP BY s.shop_id, s.item_id, s.date_block_num
)
"""


wr.athena.read_sql_query(
    QUERY_GOLD_SALES,
    database = GOLD_DB,
    ctas_approach = False,
)
print(f"✓ Gold/sales_monthly creada")

# %%
# Verificación de creación de Gold

df_gold_sample = wr.athena.read_sql_query(
    f"SELECT * FROM {GOLD_DB}.sales_monthly ORDER BY date_block_num DESC LIMIT 5",
    database = GOLD_DB,
    ctas_approach = False,
)
df_gold_sample

# %%
# Verificación meses 

df_check = wr.athena.read_sql_query(
    f"SELECT COUNT(DISTINCT date_block_num) AS meses FROM {GOLD_DB}.sales_monthly",
    database=GOLD_DB, ctas_approach=False,
)
assert df_check["meses"].iloc[0] == 34, "Gold no tiene los 34 meses esperados"
print(f"✓ Gold validada: {df_check['meses'].iloc[0]} meses presentes")
