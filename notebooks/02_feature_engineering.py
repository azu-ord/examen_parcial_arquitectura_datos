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
# # Feature Engineering — 1C Company Forecast
#
# ## Diagrama de flujo
#
# ```
# S3 Gold/sales_monthly  →  Feature Engineering  →  S3 Gold/features_ml
# (Bronze/Silver/Gold)                              (input del modelo)
# ```

# %%
# %pip install -r ../requirements.txt -q

# %% [markdown]
# ## 0. Configuración

# %%
import yaml
import awswrangler as wr
import pandas as pd
import numpy as np

with open("../config.yaml") as f:
    CFG = yaml.safe_load(f)
 
BUCKET     = CFG["aws"]["s3_bucket"]
GOLD_PATH  = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['gold']}"
GOLD_DB    = CFG["aws"]["glue"]["gold_db"]
 
EVAL_PERIOD = CFG["modeling"]["eval_period"]   # 33
TARGET_COL  = CFG["modeling"]["target_col"]    # item_cnt_month
 
print(f"✓ Config cargada")
print(f"  Gold DB    : {GOLD_DB}")
print(f"  Gold Path  : {GOLD_PATH}")
print(f"  Eval period: {EVAL_PERIOD}")

# %% [markdown]
# ## 1. Cargar datos desde Gold
#
# Carga de datos desde sales_monthly en Gold

# %%
# Carga sales_montly
df_sales = wr.athena.read_sql_query(
    f"SELECT * FROM {GOLD_DB}.sales_monthly ORDER BY shop_id, item_id, date_block_num",
    database      = GOLD_DB,
    ctas_approach = False,
)
print(f"✓ sales_monthly : {len(df_sales):,} filas")
df_sales.head()

# %%
# Ajuste de tipos de variables

df_sales["shop_id"]        = df_sales["shop_id"].astype("int16")
df_sales["item_id"]        = df_sales["item_id"].astype("int32")
df_sales["date_block_num"] = df_sales["date_block_num"].astype("int8")
df_sales["item_cnt_month"] = df_sales["item_cnt_month"].astype("float32")
 
print(f"✓ sales_monthly: {len(df_sales):,} filas")

# %% [markdown]
# ## 2. Cálculos globales
#
# - Promedio por item
# - Promedio por tienda

# %%
df_item_avg = (
    df_sales
    .query("date_block_num < @EVAL_PERIOD")
    .groupby("item_id")["item_cnt_month"]
    .mean()
    .rename("item_avg_global")
    .reset_index()
)
df_item_avg["item_avg_global"] = df_item_avg["item_avg_global"].astype("float32")
 
df_shop_avg = (
    df_sales
    .query("date_block_num < @EVAL_PERIOD")
    .groupby("shop_id")["item_cnt_month"]
    .mean()
    .rename("shop_avg_global")
    .reset_index()
)
df_shop_avg["shop_avg_global"] = df_shop_avg["shop_avg_global"].astype("float32")
 
print(f"✓ Promedios globales")
print(f"  item_avg_global — media: {df_item_avg['item_avg_global'].mean():.2f}")
print(f"  shop_avg_global — media: {df_shop_avg['shop_avg_global'].mean():.2f}")

# %% [markdown]
# # 3. Tabla  mes-tienda-item

# %%
# Filtar por shop-item activos

print(f"Pares activos: {df_sales[['shop_id','item_id']].drop_duplicates().shape[0]:,}")
 
ALL_PERIODS  = pd.DataFrame({"date_block_num": pd.array(range(0, EVAL_PERIOD + 1), dtype="int8")})
ACTIVE_PAIRS = df_sales[["shop_id", "item_id"]].drop_duplicates()
 
# Cross join: cada par × cada período
df_grid = ACTIVE_PAIRS.merge(ALL_PERIODS, how="cross")

del ACTIVE_PAIRS, ALL_PERIODS
 
print(f"✓  Tabla mes-tienda-tiem: {len(df_grid):,} filas")

# %%
# Unión mes-tienda-item + ventas
df_features = (
    df_grid
    .merge(
        df_sales[["shop_id", "item_id", "date_block_num", "item_cnt_month"]],
        on  = ["shop_id", "item_id", "date_block_num"],
        how = "left",
    )
    .assign(
        item_cnt_month = lambda df_: df_["item_cnt_month"].fillna(0.0).clip(0, 20),
    )
    .sort_values(["shop_id", "item_id", "date_block_num"])
    .reset_index(drop=True)
)
 
assert len(df_features) == len(df_grid), "La tabla perdió filas en el merge"
assert df_features["item_cnt_month"].isna().sum() == 0, "Hay NaN en el target"


del df_grid, df_sales
 
print(f"✓  Tabla mes-tienda-tiem con ventas: {len(df_features):,} filas")

# %% [markdown]
# ## 3. Lag - Periodos anteriores
#

# %%
LAG_PERIODS = [1, 2, 3, 6, 12]
 
for lag in LAG_PERIODS:
    df_features[f"lag_{lag}"] = (
        df_features
        .groupby(["shop_id", "item_id"])["item_cnt_month"]
        .shift(lag)
        .astype("float32")  
    )
 
print("Lag features creados:")
for lag in LAG_PERIODS:
    n_valid = df_features[f"lag_{lag}"].notna().sum()
    print(f"  lag_{lag:2d}: {n_valid:,} válidos")

# %% [markdown]
# ## 4. Cálculo de media movil
#
# - Media móvil para 3, 6 y 12 meses
# - shift(1) para evitar data leakage, no considera mes actual

# %%
ROLLING_WINDOWS = [3, 6, 12]
 
for window in ROLLING_WINDOWS:
    df_features[f"rolling_mean_{window}"] = (
        df_features
        .groupby(["shop_id", "item_id"])["item_cnt_month"]
        .transform(
            lambda x: x.shift(1).rolling(window=window, min_periods=1).mean()
        )
        .astype("float32")  
    )
 
df_features["rolling_std_3"] = (
    df_features
    .groupby(["shop_id", "item_id"])["item_cnt_month"]
    .transform(lambda x: x.shift(1).rolling(window=3, min_periods=1).std().fillna(0))
    .astype("float32")
)
 
print("Promedios móviles creados:")
for w in ROLLING_WINDOWS:
    print(f"  rolling_mean_{w}: {df_features[f'rolling_mean_{w}'].notna().sum():,} válidos")

# %% [markdown]
# ## 6. Promedio histórico por item y tienda

# %%
df_features = (
    df_features
    .merge(df_item_avg, on="item_id", how="left")
    .merge(df_shop_avg, on="shop_id", how="left")
)

del df_item_avg, df_shop_avg
 
print("✓ Features globales agregados")
print(f"  item_avg_global — media: {df_features['item_avg_global'].mean():.2f}")
print(f"  shop_avg_global — media: {df_features['shop_avg_global'].mean():.2f}")

# %% [markdown]
# ## 7. Train / Eval
#
# - Meses 0-32 → TRAIN
# - Mes 33     → EVAL
# - Mes 34     → PREDICT 

# %%
# Excluir filas sin lag_1
df_model_ready = df_features.dropna(subset=["lag_1"])
 
df_train = df_model_ready.query("date_block_num <= @EVAL_PERIOD - 1")
df_eval  = df_model_ready.query("date_block_num == @EVAL_PERIOD")
 
del df_model_ready 
 
print(f"✓ Splits definidos:")
print(f"  Train : {len(df_train):,} filas (meses 1–{EVAL_PERIOD-1})")
print(f"  Eval  : {len(df_eval):,} filas (mes {EVAL_PERIOD})")

# %% [markdown]
# ## 8. Validación

# %%
FEATURE_COLS = [
    "lag_1", "lag_2", "lag_3", "lag_6", "lag_12",
    "rolling_mean_3", "rolling_mean_6", "rolling_mean_12",
    "rolling_std_3",
    "item_avg_global", "shop_avg_global",
]
 
assert len(df_train) > 0,                    "Train vacío"
assert len(df_eval)  > 0,                    "Eval vacío"
assert df_train[TARGET_COL].min() >= 0,      "Target negativo en train"
assert df_train[TARGET_COL].max() <= 20,     "Target fuera de clip [0,20]"
 
nan_counts   = df_train[FEATURE_COLS].isna().sum()
nan_features = nan_counts[nan_counts > 0]
if len(nan_features) > 0:
    print("Features con NaN en train:")
    print(nan_features)
else:
    print("✓ Sin NaN en features de train")
 
print(f"\nResumen de features:")
print(df_train[FEATURE_COLS].describe().round(2))

# %% [markdown]
# ## 9. Cargar features_ml en gold

# %%
wr.catalog.delete_table_if_exists(database=GOLD_DB, table="features_ml")
wr.s3.delete_objects(f"{GOLD_PATH}/features_ml/")
 
wr.s3.to_parquet(
    df             = df_features,
    path           = f"{GOLD_PATH}/features_ml/",
    dataset        = True,
    database       = GOLD_DB,
    table          = "features_ml",
    partition_cols = ["date_block_num"],
    compression    = "snappy",
    mode           = "overwrite",
)
 
print(f"✓ features_ml guardada en Gold: {len(df_features):,} filas")
print(f"  Features: {FEATURE_COLS}")

# %%
