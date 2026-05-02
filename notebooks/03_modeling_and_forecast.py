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
# # Modelado, Evaluación y Pre-cómputo de Pronósticos
#
# ```
# Gold/features_ml  →  Naive Baseline  →  Métricas eval  →  RDS evaluation_metrics
#                   →  XGBoost         →  Pronósticos    →  S3 Gold/forecasts
#                                                         →  RDS forecasts
#                                                         →  RDS model_run_log
# ```

# %%
# %pip install xgboost -q

# %% [markdown]
# ## 0. Configuración

# %%
import os
import gc
import time
import logging
import yaml
import boto3
import pickle
import warnings

import awswrangler as wr
import pandas as pd
import numpy as np
import xgboost as xgb
import matplotlib.pyplot as plt

from sklearn.metrics import mean_squared_error, mean_absolute_error

warnings.filterwarnings("ignore")

os.makedirs("../artifacts", exist_ok=True)

# Logging
LOG_FILE = "../artifacts/pipeline.log"

logging.basicConfig(
    level    = logging.INFO,
    format   = "%(asctime)s | %(levelname)s | %(message)s",
    datefmt  = "%Y-%m-%d %H:%M:%S",
    handlers = [
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, mode="a", encoding="utf-8"),
    ],
    force = True,
)
log = logging.getLogger("notebook_03")

pipeline_start  = time.time()
pipeline_status = "success"

log.info("=" * 60)
log.info("INICIO pipeline notebook 03 — modelado y pronósticos")
log.info("=" * 60)

with open("../config.yaml") as f:
    CFG = yaml.safe_load(f)

BUCKET      = CFG["aws"]["s3_bucket"]
GOLD_PATH   = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['gold']}"
GOLD_DB     = CFG["aws"]["glue"]["gold_db"]
SECRET_NAME = CFG["aws"]["secret_name"]
EVAL_PERIOD = CFG["modeling"]["eval_period"]    # 33
TARGET_COL  = CFG["modeling"]["target_col"]     # item_cnt_month
RMSE_THRESH = CFG["modeling"]["rmse_threshold"] # 5.0
RANDOM_SEED = CFG["modeling"]["random_seed"]    #123

FEATURE_COLS = [
    "lag_1", "lag_2", "lag_3", "lag_6", "lag_12",
    "rolling_mean_3", "rolling_mean_6", "rolling_mean_12",
    "rolling_std_3",
    "item_avg_global", "shop_avg_global",
    "shop_id", "item_id",
]

MODEL_VERSION = "v1.0"

# Leer solo columnas necesarias
COLS_LOAD = list(dict.fromkeys(
    ["shop_id", "item_id", "date_block_num", "item_cnt_month"] + FEATURE_COLS
))

log.info(f"Config cargada — bucket: {BUCKET}")
log.info(f"EVAL_PERIOD={EVAL_PERIOD} | RMSE_THRESH={RMSE_THRESH} | features={len(FEATURE_COLS)}")


def reduce_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    """Reduce tipos de datos para ahorrar memoria (igual que en Notebook 02)."""
    df["shop_id"]        = df["shop_id"].astype("int16")
    df["item_id"]        = df["item_id"].astype("int32")
    df["date_block_num"] = df["date_block_num"].astype("int8")
    df["item_cnt_month"] = df["item_cnt_month"].astype("float32")
    for col in FEATURE_COLS:
        if col in df.columns and df[col].dtype == "float64":
            df[col] = df[col].astype("float32")
    return df

# %% [markdown]
# ## 1. Cargar features desde Gold Layer
#
# Carga por chunks 

# %%
try:
    # TRAIN (meses 1–32)
    t0 = time.time()
    log.info(f"Cargando train desde S3 en chunks (meses 1–{EVAL_PERIOD-1})...")

    X_chunks, y_chunks = [], []

    COLS_S3 = [c for c in COLS_LOAD if c != "date_block_num"]

    for chunk in wr.s3.read_parquet(
        path             = f"{GOLD_PATH}/features_ml/",
        dataset          = True,
        columns          = COLS_S3,
        partition_filter = lambda x: int(x["date_block_num"]) <= EVAL_PERIOD - 1,
        chunked          = True,
    ):
        chunk = chunk.dropna(subset=["lag_1"])
        chunk = reduce_dtypes(chunk)
        chunk[FEATURE_COLS] = chunk[FEATURE_COLS].fillna(0)

        X_chunks.append(chunk[FEATURE_COLS].values.astype("float32"))
        y_chunks.append(chunk[TARGET_COL].values.astype("float32"))

        del chunk
        gc.collect()

    X_train = np.vstack(X_chunks)
    y_train = np.concatenate(y_chunks)
    del X_chunks, y_chunks
    gc.collect()

    log.info(f"Train cargado: {X_train.shape[0]:,} filas | "
             f"{X_train.nbytes / 1024**2:.1f} MB | {time.time()-t0:.1f}s")

    # EVAL (mes 33)
    t0 = time.time()
    log.info(f"Cargando eval desde S3 (mes {EVAL_PERIOD})...")

    df_eval = wr.s3.read_parquet(
        path             = f"{GOLD_PATH}/features_ml/",
        dataset          = True,
        columns          = COLS_S3,
        partition_filter = lambda x: int(x["date_block_num"]) == EVAL_PERIOD,
    )
    df_eval = df_eval.dropna(subset=["lag_1"]).reset_index(drop=True)
    df_eval = reduce_dtypes(df_eval)
    df_eval[FEATURE_COLS] = df_eval[FEATURE_COLS].fillna(0)

    log.info(f"Eval cargado: {len(df_eval):,} filas | "
             f"{df_eval.memory_usage(deep=True).sum()/1024**2:.1f} MB | "
             f"{time.time()-t0:.1f}s")

except Exception as e:
    pipeline_status = "failed"
    log.error(f"Error cargando features_ml desde S3: {e}")
    raise

# %% [markdown]
# ## 2. Baseline Naive — el punto de comparación
#
# Predice que el mes siguiente tendrá las mismas ventas que el mismo mes
# del año pasado (lag_12). Si lag_12 = 0, usa lag_1 como fallback.

# %%
df_eval["pred_naive"] = np.where(
    df_eval["lag_12"] > 0,
    df_eval["lag_12"],
    df_eval["lag_1"],
).clip(0, 20)

y_true  = df_eval[TARGET_COL].values
y_naive = df_eval["pred_naive"].values

rmse_naive = np.sqrt(mean_squared_error(y_true, y_naive))
mae_naive  = mean_absolute_error(y_true, y_naive)
mask       = y_true > 0
mape_naive = np.mean(np.abs((y_true[mask] - y_naive[mask]) / y_true[mask])) * 100

log.info(f"Naive — RMSE: {rmse_naive:.4f} | MAE: {mae_naive:.4f} | MAPE: {mape_naive:.2f}%")

# %% [markdown]
# ## 3. Modelo XGBoost

# %%
X_eval = df_eval[FEATURE_COLS].values.astype("float32")
y_eval = df_eval[TARGET_COL].values.astype("float32")

model = xgb.XGBRegressor(
    n_estimators         = 1000,
    learning_rate        = 0.05,
    max_depth            = 6,
    min_child_weight     = 5,
    subsample            = 0.8,
    colsample_bytree     = 0.8,
    random_state         = RANDOM_SEED,
    n_jobs               = -1,
    early_stopping_rounds= 50,
    verbosity            = 0,
    eval_metric          = "rmse",
)

try:
    t0 = time.time()
    log.info("Iniciando entrenamiento XGBoost...")

    model.fit(
        X_train, y_train,
        eval_set = [(X_eval, y_eval)],
        verbose  = 100,
    )

    train_duration = time.time() - t0
    log.info(f"Entrenamiento completo — {model.best_iteration} árboles | {train_duration:.1f}s")

    # Eliminar matrices para liberar memoria
    del X_train, y_train
    log.info("X_train, y_train liberados de memoria")

except Exception as e:
    pipeline_status = "failed"
    log.error(f"Error durante el entrenamiento XGBoost: {e}")
    raise

# %% [markdown]
# ## 4. Evaluación del modelo XGBoost

# %%
df_eval["pred_xgb"] = model.predict(X_eval).clip(0, 20)
y_pred = df_eval["pred_xgb"].values

del X_eval, y_eval
log.info("X_eval, y_eval liberados de memoria")

rmse_xgb    = np.sqrt(mean_squared_error(y_true, y_pred))
mae_xgb     = mean_absolute_error(y_true, y_pred)
mape_xgb    = np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100
mejora_rmse = (rmse_naive - rmse_xgb) / rmse_naive * 100


log.info(f"XGBoost — RMSE: {rmse_xgb:.4f} | MAE: {mae_xgb:.4f} | MAPE: {mape_xgb:.2f}%")
log.info(f"Mejora RMSE vs naive: {mejora_rmse:.1f}%")

if rmse_xgb < RMSE_THRESH:
    log.info(f"✓ RMSE {rmse_xgb:.4f} < umbral {RMSE_THRESH} — modelo aprobado")
else:
    log.warning(f" RMSE {rmse_xgb:.4f} >= umbral {RMSE_THRESH} — revisar hiperparámetros")

# %% [markdown]
# ## 5. Feature Importance

# %%
df_importance = (
    pd.DataFrame({
        "feature":    FEATURE_COLS,
        "importance": model.feature_importances_,
    })
    .sort_values("importance", ascending=False)
)

fig, ax = plt.subplots(figsize=(10, 6))
ax.barh(df_importance["feature"][::-1], df_importance["importance"][::-1], color="#185FA5")
ax.set_xlabel("Importancia (gain)")
ax.set_title("Feature Importance — XGBoost")
plt.tight_layout()
plt.savefig("../artifacts/feature_importance.png", dpi=150, bbox_inches="tight")
plt.show()
log.info("Feature importance guardada en artifacts/feature_importance.png")
log.info(df_importance.to_string(index=False))

# %% [markdown]
# ## 7. Pre-cómputo de pronósticos (mes 34)

# %%
PREDICT_PERIOD = EVAL_PERIOD + 1  # 34

df_predict = df_eval[["shop_id", "item_id"]].copy()
df_predict["date_block_num"] = PREDICT_PERIOD

df_predict["lag_1"]  = df_eval["item_cnt_month"].values       # exacto: ventas mes 33
df_predict["lag_2"]  = df_eval["lag_1"].values                # exacto: ventas mes 32
df_predict["lag_3"]  = df_eval["lag_2"].values                # exacto: ventas mes 31
df_predict["lag_6"]  = df_eval["lag_6"].values   # ≈ off-by-one: necesitaría lag_5
df_predict["lag_12"] = df_eval["lag_12"].values  # ≈ off-by-one: necesitaría lag_11


df_predict["rolling_mean_3"]  = (df_eval["rolling_mean_3"]  * 2 + df_eval["item_cnt_month"]) / 3
df_predict["rolling_mean_6"]  = (df_eval["rolling_mean_6"]  * 5 + df_eval["item_cnt_month"]) / 6
df_predict["rolling_mean_12"] = (df_eval["rolling_mean_12"] * 11 + df_eval["item_cnt_month"]) / 12
df_predict["rolling_std_3"]   = df_eval["rolling_std_3"].values

df_predict["item_avg_global"] = df_eval["item_avg_global"].values
df_predict["shop_avg_global"] = df_eval["shop_avg_global"].values

df_predict[FEATURE_COLS] = df_predict[FEATURE_COLS].fillna(0)

X_predict = df_predict[FEATURE_COLS].values.astype("float32")
df_predict["forecast_qty"] = model.predict(X_predict).clip(0, 20)

#Intervalos: items con varianza 0 de los últimos 3 meses, utilizan +-RMSE como piso
UNCERTAINTY_FLOOR = rmse_xgb
df_predict["rolling_std_adj"] = np.maximum(
    df_predict["rolling_std_3"],
    UNCERTAINTY_FLOOR,
)

df_predict["forecast_ic_lo"] = (
    df_predict["forecast_qty"] - df_predict["rolling_std_adj"]
).clip(0, 20)
df_predict["forecast_ic_hi"] = (
    df_predict["forecast_qty"] + df_predict["rolling_std_adj"]
).clip(0, 20)
df_predict["model_version"]  = MODEL_VERSION


del X_predict
log.info("X_predict liberado de memoria")

pct_floored = (df_predict["rolling_std_3"] < UNCERTAINTY_FLOOR).mean() * 100
log.info(f"Pronósticos calculados para {len(df_predict):,} pares")
log.info(f"Forecast medio: {df_predict['forecast_qty'].mean():.2f} | máximo: {df_predict['forecast_qty'].max():.2f}")
log.info(f"Intervalo — piso RMSE aplicado a {pct_floored:.1f}% de pares")

df_predict[["shop_id", "item_id", "forecast_qty", "forecast_ic_lo", "forecast_ic_hi"]].head(5)

# %% [markdown]
# ## 8. Guardar modelo en S3

# %%
try:
    with open("../artifacts/model_xgb.pkl", "wb") as f:
        pickle.dump(model, f)

    s3_client = boto3.client("s3")
    s3_key    = f"1c-forecast/models/{MODEL_VERSION}/model_xgb.pkl"

    with open("../artifacts/model_xgb.pkl", "rb") as f:
        s3_client.upload_fileobj(f, BUCKET, s3_key)

    log.info(f"Modelo guardado en s3://{BUCKET}/{s3_key}")

except Exception as e:
    pipeline_status = "failed"
    log.error(f"Error guardando modelo en S3: {e}")
    raise

# %% [markdown]
# ## 9. Guardar pronósticos en S3 en Gold

# %%
try:
    wr.catalog.delete_table_if_exists(database=GOLD_DB, table="forecasts")
    wr.s3.delete_objects(f"{GOLD_PATH}/forecasts/")

    wr.s3.to_parquet(
        df       = df_predict[["shop_id", "item_id", "date_block_num",
                                "forecast_qty", "forecast_ic_lo", "forecast_ic_hi",
                                "model_version"]],
        path     = f"{GOLD_PATH}/forecasts/",
        dataset  = True,
        database = GOLD_DB,
        table    = "forecasts",
        mode     = "overwrite",
    )
    log.info(f"Forecasts guardados en S3 Gold: {len(df_predict):,} registros")

except Exception as e:
    pipeline_status = "failed"
    log.error(f"Error guardando forecasts en S3: {e}")
    raise

# %% [markdown]
# ## 10. Guardar métricas de evaluación en S3

# %%
try:
    df_metrics_item = (
        df_eval
        .assign(
            abs_error = lambda df_: np.abs(df_[TARGET_COL] - df_["pred_xgb"]),
            pct_error = lambda df_: np.where(
                df_[TARGET_COL] > 0,
                np.abs(df_[TARGET_COL] - df_["pred_xgb"]) / df_[TARGET_COL],
                np.nan
            ),
        )
        .assign(
            rmse          = lambda df_: df_["abs_error"] ** 2,
            mae           = lambda df_: df_["abs_error"],
            forecast_qty  = lambda df_: df_["pred_xgb"],
            actual_qty    = lambda df_: df_[TARGET_COL],
            granularity   = "item",
            eval_period   = EVAL_PERIOD,
            model_version = MODEL_VERSION,
        )
        [["shop_id", "item_id", "granularity", "rmse", "mae", "pct_error",
          "forecast_qty", "actual_qty", "eval_period", "model_version"]]
        .rename(columns={"pct_error": "mape"})
    )
    df_metrics_item["rmse"] = np.sqrt(df_metrics_item["rmse"])

    df_metrics_global = pd.DataFrame([{
        "shop_id":       -1,
        "item_id":       -1,
        "granularity":   "global",
        "rmse":          rmse_xgb,
        "mae":           mae_xgb,
        "mape":          mape_xgb / 100,
        "forecast_qty":  None,
        "actual_qty":    None,
        "eval_period":   EVAL_PERIOD,
        "model_version": MODEL_VERSION,
    }])

    df_metrics_all = pd.concat([df_metrics_item, df_metrics_global], ignore_index=True)

    
    del df_eval, df_metrics_item
    log.info("df_eval, df_metrics_item liberados de memoria")

    wr.catalog.delete_table_if_exists(database=GOLD_DB, table="evaluation_metrics")
    wr.s3.delete_objects(f"{GOLD_PATH}/evaluation_metrics/")

    wr.s3.to_parquet(
        df       = df_metrics_all,
        path     = f"{GOLD_PATH}/evaluation_metrics/",
        dataset  = True,
        database = GOLD_DB,
        table    = "evaluation_metrics",
        mode     = "overwrite",
    )
    log.info(f"Métricas guardadas en S3 Gold: {len(df_metrics_all):,} registros")

except Exception as e:
    pipeline_status = "failed"
    log.error(f"Error guardando métricas en S3: {e}")
    raise
