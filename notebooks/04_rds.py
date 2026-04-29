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
# # Notebook 04 - Carga a RDS
#
#
# Los notebooks anteriores produjeron estas capas en S3:
#
# | Notebook | Capa | Contenido |
# |----------|------|-----------|
# | 01 - ETL | Bronze / Silver | datos crudos y limpios de 1C Company |
# | 02 - Features | Silver | lags, rolling means, join item+shop |
# | 03 - Modelado | Gold | `forecasts` y `evaluation_metrics` por XGBoost |
#
# Este notebook agrega la capa **RDS**.

# %% [markdown]
# ## Arquitectura

# %%
from IPython.display import HTML

HTML("""
<pre class="mermaid" style="background:white; padding:16px;">
%%{init: {'theme':'base', 'themeVariables': {
    'primaryColor':'#e3f2fd','primaryTextColor':'#000',
    'primaryBorderColor':'#1565c0','lineColor':'#546e7a'
}}}%%
graph TB
    subgraph S3["Amazon S3 - Data Lake"]
        direction TB
        SLV["🥈 Silver\nshops · items"]
        GLD["🥇 Gold\nforecasts · evaluation_metrics"]
    end

    subgraph RDS["Amazon RDS PostgreSQL (itam-1c-forecast-rds)"]
        direction TB
        PRI["🔵 Primaria\nCRUD + carga inicial"]
        REP["🟢 Réplica\nlecturas de Streamlit"]
        PRI -->|replicación asíncrona| REP
    end

    subgraph APP["Aplicación"]
        STR["Streamlit\n(Miembro 2)"]
    end

    SLV -->|Notebook 04| PRI
    GLD -->|Notebook 04| PRI
    REP -->|SELECT| STR

    classDef silver fill:#eceff1,stroke:#546e7a,color:#000
    classDef gold fill:#fff8e1,stroke:#f9a825,color:#000
    classDef pri fill:#e3f2fd,stroke:#1565c0,color:#000
    classDef rep fill:#e8f5e9,stroke:#2e7d32,color:#000
    classDef app fill:#f3e5f5,stroke:#7b1fa2,color:#000

    class SLV silver
    class GLD gold
    class PRI pri
    class REP rep
    class STR app
</pre>
<script type="module">
  import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs';
  mermaid.initialize({ startOnLoad: false });
  await mermaid.run();
</script>
""")

# %% [markdown]
# ## Instalación de dependencias
#
# Ejecutar esta celda una sola vez. `%pip` instala en el kernel activo de
# SageMaker Studio - **no usar `!pip`**, puede instalar en el Python incorrecto.

# %%
# %pip install sqlalchemy psycopg2-binary awswrangler pyyaml -q

# %% [markdown]
# ---
#
# ## 1. Conexión a RDS
#
# ### Imports y configuración

# %%
import json
import logging
import sys
import time
import warnings
import boto3
import awswrangler as wr
import pandas as pd
import yaml

from sqlalchemy import (
    create_engine,
    select,
    text,
    insert,
    Integer, String, Float, BigInteger, DateTime, Boolean,
    ForeignKey,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Session,
    mapped_column,
    Mapped,
)
from typing import Optional

warnings.filterwarnings("ignore")

# Logging
logging.basicConfig(
    level   = logging.INFO,
    format  = "%(asctime)s | %(levelname)s | %(message)s",
    datefmt = "%Y-%m-%d %H:%M:%S",
    force   = True,
)
log = logging.getLogger("notebook_04")

# Configuración
with open("../config.yaml") as f:
    CFG = yaml.safe_load(f)

BUCKET        = CFG["aws"]["s3_bucket"]
SILVER_PATH   = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['silver']}"
GOLD_PATH     = f"s3://{BUCKET}/{CFG['aws']['s3_paths']['gold']}"
SECRET_NAME   = CFG["aws"]["secret_name"]   # "itam/rds/1c-forecast/credentials"
REGION        = CFG["aws"]["region"]
EVAL_PERIOD   = CFG["modeling"]["eval_period"]   # 33
MODEL_VERSION = "v1.0"
STACK_NAME    = "itam-1c-forecast-rds"

log.info("Config cargada - bucket: %s | región: %s", BUCKET, REGION)

# %% [markdown]
# ### Obtener credenciales desde Secrets Manager

# %%
from botocore.exceptions import ClientError
from sqlalchemy.exc import SQLAlchemyError

def get_secret(secret_name: str, region_name: str = "us-east-1") -> dict:
    """Lee las credenciales del RDS desde AWS Secrets Manager."""
    session = boto3.session.Session()
    client  = session.client(service_name="secretsmanager", region_name=region_name)
    try:
        response = client.get_secret_value(SecretId=secret_name)
    except ClientError as e:
        log.error("Error al obtener el secret: %s", e)
        raise
    return json.loads(response["SecretString"])


creds = get_secret(SECRET_NAME, REGION)

RDS_ENDPOINT = "itam-forecast-150215480648.c63uaymyow80.us-east-1.rds.amazonaws.com" 
DB_NAME      = creds["dbname"]
DB_USER      = creds["username"]
DB_PASSWORD  = creds["password"]
DB_PORT      = creds["port"]

engine = create_engine(
    f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{RDS_ENDPOINT}:{DB_PORT}/{DB_NAME}"
)

# Verificación de conexión
try:
    with engine.connect() as conn:
        print("✓ Conexión exitosa a RDS PostgreSQL")
except SQLAlchemyError as e:
    print(f"✗ Error de conexión: {e}")

# %% [markdown]
# ---
# ## 2: Schema con SQLAlchemy 

# %%
class Base(DeclarativeBase):
    pass


# Tablas capa silver

class Shop(Base):
    """Catálogo de tiendas : Silver/shops."""
    __tablename__ = "shops"
    shop_id:   Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_name: Mapped[str] = mapped_column(String(200))


class ProductCatalog(Base):
    """Catálogo de productos : Silver/items."""
    __tablename__ = "product_catalog"
    item_id:              Mapped[int] = mapped_column(Integer, primary_key=True)
    item_name:            Mapped[str] = mapped_column(String(500))
    item_category_id:     Mapped[Optional[int]] = mapped_column(Integer)
    item_category_name:   Mapped[Optional[str]] = mapped_column(String(200))
    general_category:      Mapped[Optional[str]] = mapped_column(String(200))


# Tablas capa gold

class Forecast(Base):
    """Pronósticos pre-computados: Gold/forecasts."""
    __tablename__ = "forecasts"
    shop_id:         Mapped[int]   = mapped_column(Integer, ForeignKey("shops.shop_id"),            primary_key=True)
    item_id:         Mapped[int]   = mapped_column(Integer, ForeignKey("product_catalog.item_id"),  primary_key=True)
    date_block_num:  Mapped[int]   = mapped_column(Integer, primary_key=True)
    model_version:   Mapped[str]   = mapped_column(String(20), primary_key=True)
    forecast_qty:    Mapped[float] = mapped_column(Float)
    forecast_ic_lo:  Mapped[float] = mapped_column(Float)
    forecast_ic_hi:  Mapped[float] = mapped_column(Float)


class EvaluationMetric(Base):
    """Métricas de evaluación por par shop+item: Gold/evaluation_metrics."""
    __tablename__ = "evaluation_metrics"
    shop_id:       Mapped[int]   = mapped_column(Integer, primary_key=True)
    item_id:       Mapped[int]   = mapped_column(Integer, primary_key=True)
    granularity:   Mapped[str]   = mapped_column(String(20), primary_key=True)   
    eval_period:   Mapped[int]   = mapped_column(Integer, primary_key=True)
    model_version: Mapped[str]   = mapped_column(String(20), primary_key=True)
    rmse:          Mapped[Optional[float]] = mapped_column(Float)
    mae:           Mapped[Optional[float]] = mapped_column(Float)
    mape:          Mapped[Optional[float]] = mapped_column(Float)
    forecast_qty:  Mapped[Optional[float]] = mapped_column(Float)
    actual_qty:    Mapped[Optional[float]] = mapped_column(Float)


# Tablas que se llenan en streamlit

class Feedback(Base):
    """Retroalimentación del usuario - la llena Streamlit."""
    __tablename__ = "feedback"
    feedback_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id:     Mapped[int] = mapped_column(Integer, ForeignKey("shops.shop_id"))
    item_id:     Mapped[int] = mapped_column(Integer, ForeignKey("product_catalog.item_id"))
    user_email:  Mapped[Optional[str]] = mapped_column(String(200))
    comment:     Mapped[Optional[str]] = mapped_column(String(1000))
    created_at:  Mapped[Optional[str]] = mapped_column(DateTime)


class FlaggedProduct(Base):
    """Productos marcados como flags - los marca Streamlit."""
    __tablename__ = "flagged_products"
    flagged_id:  Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id:     Mapped[int] = mapped_column(Integer, ForeignKey("shops.shop_id"))
    item_id:     Mapped[int] = mapped_column(Integer, ForeignKey("product_catalog.item_id"))
    reason:      Mapped[Optional[str]] = mapped_column(String(500))
    flagged_at:  Mapped[Optional[str]] = mapped_column(DateTime)


class ModelRunLog(Base):
    """Registro de ejecuciones del pipeline."""
    __tablename__ = "model_run_log"
    run_id:        Mapped[int]   = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_ts:        Mapped[Optional[str]] = mapped_column(DateTime)
    model_version: Mapped[Optional[str]] = mapped_column(String(20))
    n_forecasts:   Mapped[Optional[int]] = mapped_column(BigInteger)
    n_metrics:     Mapped[Optional[int]] = mapped_column(BigInteger)
    rmse:          Mapped[Optional[float]] = mapped_column(Float)
    mae:           Mapped[Optional[float]] = mapped_column(Float)
    mape:          Mapped[Optional[float]] = mapped_column(Float)
    eval_period:   Mapped[Optional[int]] = mapped_column(Integer)
    status:        Mapped[Optional[str]] = mapped_column(String(20))


log.info("✓ 7 clases ORM definidas: shops, product_catalog, forecasts, "
         "evaluation_metrics, feedback, flagged_products, model_run_log")

# %% [markdown]
# ### Diagrama Entidad-Relación (ERD)

# %%
HTML("""
<pre class="mermaid" style="background:white; padding:16px;">
erDiagram
    SHOPS {
        int     shop_id      PK
        string  shop_name
    }
    PRODUCT_CATALOG {
        int     item_id             PK
        string  item_name
        int     item_category_id
        string  item_category_name
        string  general_category
    }
    FORECASTS {
        int     shop_id        PK,FK
        int     item_id        PK,FK
        int     date_block_num PK
        string  model_version  PK
        float   forecast_qty
        float   forecast_ic_lo
        float   forecast_ic_hi
    }
    EVALUATION_METRICS {
        int     shop_id       PK,FK
        int     item_id       PK,FK
        string  granularity   PK
        int     eval_period   PK
        string  model_version PK
        float   rmse
        float   mae
        float   mape
    }
    FEEDBACK {
        int     feedback_id  PK
        int     shop_id      FK
        int     item_id      FK
        string  user_email
        string  comment
        datetime created_at
    }
    FLAGGED_PRODUCTS {
        int     flagged_id  PK
        int     shop_id     FK
        int     item_id     FK
        string  reason
        datetime flagged_at
    }
    MODEL_RUN_LOG {
        int     run_id        PK
        datetime run_ts
        string  model_version
        int     n_forecasts
        float   rmse
        string  status
    }

    SHOPS           ||--o{ FORECASTS          : "tiene pronósticos"
    PRODUCT_CATALOG ||--o{ FORECASTS          : "tiene pronósticos"
    SHOPS           ||--o{ EVALUATION_METRICS : "tiene métricas"
    PRODUCT_CATALOG ||--o{ EVALUATION_METRICS : "tiene métricas"
    SHOPS           ||--o{ FEEDBACK           : "recibe feedback"
    PRODUCT_CATALOG ||--o{ FEEDBACK           : "recibe feedback"
    SHOPS           ||--o{ FLAGGED_PRODUCTS   : "tiene productos marcados"
    PRODUCT_CATALOG ||--o{ FLAGGED_PRODUCTS   : "tiene productos marcados"
</pre>
<script type="module">
  import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs';
  mermaid.initialize({ startOnLoad: false });
  await mermaid.run();
</script>
""")

# %% [markdown]
# ### Crear el schema en PostgreSQL

# %%
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

# Verificación de existencia de tablas
with engine.connect() as conn:
    result = conn.execute(text("""
        SELECT tablename FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY tablename
    """))
    tablas = [row[0] for row in result]

log.info("✓ Tablas en PostgreSQL: %s", tablas)

# %% [markdown]
# ---
# ## 3. Carga de tablas desde Silver
#
# - `shops`: 60 tiendas con `shop_id`, `shop_name`, `city`
# - `items`: 22,000 productos aprox con `item_id`, `item_name`, categoría y categoría general

# %%
def load_parquet(session, model, s3_path: str, columns: list) -> int:
    """Lee un Parquet desde S3 y lo inserta en la tabla RDS.
    
    Returns:
        Número de filas insertadas.
    """
    df = wr.s3.read_parquet(path=s3_path, dataset=True, columns=columns)

    records = [
        {k: None if pd.isnull(v) else v for k, v in row.items()}
        for row in df.to_dict(orient="records")
    ]

    session.execute(insert(model), records)
    log.info("✓ %s: %d filas cargadas", model.__tablename__, len(records))
    return len(records)


# %% [markdown]
# ### Cargar shops y product_catalog
#
# Por las **Foreign Keys**: `shops` y `product_catalog` deben
# existir antes de insertar `forecasts` o `evaluation_metrics`.

# %%
t0 = time.time()

with Session(engine) as session:
    n_shops = load_parquet(
        session,
        Shop,
        s3_path = f"{SILVER_PATH}/shops/",
        columns = ["shop_id", "shop_name", "city"],
    )
    n_items = load_parquet(
        session,
        ProductCatalog,
        s3_path = f"{SILVER_PATH}/items/",
        columns = ["item_id", "item_name", "item_category_id",
                   "item_category_name", "general_category"],
    )
    session.commit()

log.info("✓ Dimensiones cargadas en %.1fs - shops: %d | items: %d",
         time.time() - t0, n_shops, n_items)

# %% [markdown]
# ### Verificar las dimensiones

# %%
df_shops_rds = pd.read_sql("SELECT * FROM shops ORDER BY shop_id LIMIT 5", engine)
log.info("Muestra de shops en RDS:\n%s", df_shops_rds.to_string(index=False))

# %% [markdown]
# ---
# ## 4. Carga de tablas desde Gold
#
# Gold contiene
# - `forecasts`: pronósticos por par `(shop_id, item_id, date_block_num)`
# - `evaluation_metrics`: RMSE, MAE, MAPE por par y de forma global

# %%
# Helpers de carga para tablas grandes

def load_forecasts(engine, s3_path: str) -> int:
    """Carga forecasts desde Gold en chunks."""
    COLS = ["shop_id", "item_id", "date_block_num",
            "forecast_qty", "forecast_ic_lo", "forecast_ic_hi", "model_version"]

    df = wr.s3.read_parquet(path=s3_path, dataset=True, columns=COLS)

    assert len(df) > 0, "Gold/forecasts está vacío - re-ejecuta Notebook 03"
    assert set(COLS).issubset(df.columns), f"Faltan columnas: {set(COLS)-set(df.columns)}"

    records = [
        {k: None if pd.isnull(v) else v for k, v in row.items()}
        for row in df.to_dict(orient="records")
    ]

    with Session(engine) as session:
        CHUNK = 10_000
        for i in range(0, len(records), CHUNK):
            session.execute(insert(Forecast), records[i : i + CHUNK])
        session.commit()

    log.info("✓ forecasts: %d filas cargadas", len(records))
    return len(records)


def load_evaluation_metrics(engine, s3_path: str) -> int:
    """Carga evaluation_metrics desde Gold."""
    COLS = ["shop_id", "item_id", "granularity", "rmse", "mae", "mape",
            "forecast_qty", "actual_qty", "eval_period", "model_version"]

    df = wr.s3.read_parquet(path=s3_path, dataset=True, columns=COLS)

    assert len(df) > 0, "Gold/evaluation_metrics está vacío - re-ejecuta Notebook 03"
    n_global = (df["shop_id"] == -1).sum()
    assert n_global > 0, "No hay métricas globales (shop_id=-1) - verifica Notebook 03"

    records = [
        {k: None if pd.isnull(v) else v for k, v in row.items()}
        for row in df[COLS].to_dict(orient="records")
    ]

    with Session(engine) as session:
        CHUNK = 10_000
        for i in range(0, len(records), CHUNK):
            session.execute(insert(EvaluationMetric), records[i : i + CHUNK])
        session.commit()

    log.info("✓ evaluation_metrics: %d filas cargadas (%d global)", len(records), n_global)
    return len(records)


# %% [markdown]
# ### Cargar forecasts

# %%
t0 = time.time()
n_forecasts = load_forecasts(engine, f"{GOLD_PATH}/forecasts/")
log.info("Forecasts cargados en %.1fs", time.time() - t0)

# %% [markdown]
# ### Cargar evaluation_metrics

# %%
t0 = time.time()
n_metrics = load_evaluation_metrics(engine, f"{GOLD_PATH}/evaluation_metrics/")
log.info("Métricas cargadas en %.1fs", time.time() - t0)

# %% [markdown]
# ---
# ## 5 Simulación de regristos para  tablas `feedback` y `flagged_products` en Streamlit

# %% [markdown]
# ### Create - INSERT
#
# Simula lo que hace Streamlit cuando un usuario deja un comentario sobre un pronóstico que parece incorrecto.

# %%
with Session(engine) as session:
    nuevo_feedback = Feedback(
        shop_id    = 0,
        item_id    = 30,
        user_email = "analista@itam.mx",
        comment    = "El pronóstico parece alto para enero - revisar datos históricos",
        created_at = pd.Timestamp.now(),
    )
    session.add(nuevo_feedback)
    session.commit()
    log.info("✓ Create: feedback_id=%s creado", nuevo_feedback.feedback_id)

# %% [markdown]
# ### Read - SELECT
#
# Consulta el pronóstico para un par `(shop_id, item_id)` específico.

# %%
df_forecast_check = pd.read_sql(
    """
    SELECT f.shop_id, s.shop_name, f.item_id, p.item_name,
           f.date_block_num, f.forecast_qty, f.forecast_ic_lo, f.forecast_ic_hi
    FROM   forecasts f
    JOIN   shops          s ON f.shop_id = s.shop_id
    JOIN   product_catalog p ON f.item_id = p.item_id
    WHERE  f.shop_id = 0
    ORDER  BY f.date_block_num
    LIMIT  5
    """,
    engine,
)
log.info("Pronósticos para shop_id=0:\n%s", df_forecast_check.to_string(index=False))

# %% [markdown]
# ### Delete - limpiar el feedback de prueba
#
# Eliminamos el registro de prueba para no contaminar los datos reales.

# %%
with Session(engine) as session:
    feedback_prueba = session.execute(
        text("SELECT feedback_id FROM feedback WHERE user_email = 'analista@itam.mx' LIMIT 1")
    ).scalar()

    if feedback_prueba:
        session.execute(
            text("DELETE FROM feedback WHERE feedback_id = :fid"),
            {"fid": feedback_prueba},
        )
        session.commit()
        log.info("✓ Delete: feedback de prueba eliminado (id=%s)", feedback_prueba)

# %% [markdown]
# ---
# ## 6. Registro de la ejecución en model_run_log
#
# Responde a *"quiero saber cuántas veces se ejecutó el pipeline y qué métricas tuvo"*.

# %%
# Leer métricas globales (shop_id = -1) para el log
df_global = pd.read_sql(
    "SELECT rmse, mae, mape, eval_period FROM evaluation_metrics "
    "WHERE shop_id = -1 AND item_id = -1 AND granularity = 'global' LIMIT 1",
    engine,
)

if len(df_global) > 0:
    g = df_global.iloc[0]
    with Session(engine) as session:
        session.execute(insert(ModelRunLog), [{
            "run_ts":        pd.Timestamp.now(),
            "model_version": MODEL_VERSION,
            "n_forecasts":   n_forecasts,
            "n_metrics":     n_metrics,
            "rmse":          round(float(g["rmse"]),  4),
            "mae":           round(float(g["mae"]),   4),
            "mape":          round(float(g["mape"]),  4),
            "eval_period":   int(g["eval_period"]),
            "status":        "success",
        }])
        session.commit()
    log.info("✓ model_run_log - RMSE=%.4f | MAE=%.4f | MAPE=%.4f",
             g["rmse"], g["mae"], g["mape"])
else:
    log.warning("No se encontraron métricas globales - model_run_log no registrado")

# %% [markdown]
# ---
# ## 7. Verificación de conteos en la RDS primaria

# %%
query_counts = """
SELECT 'shops'              AS tabla, COUNT(*) AS filas FROM shops
UNION ALL
SELECT 'product_catalog',            COUNT(*)           FROM product_catalog
UNION ALL
SELECT 'forecasts',                  COUNT(*)           FROM forecasts
UNION ALL
SELECT 'evaluation_metrics',         COUNT(*)           FROM evaluation_metrics
UNION ALL
SELECT 'feedback',                   COUNT(*)           FROM feedback
UNION ALL
SELECT 'flagged_products',           COUNT(*)           FROM flagged_products
UNION ALL
SELECT 'model_run_log',              COUNT(*)           FROM model_run_log
ORDER BY tabla
"""

df_counts = pd.read_sql(query_counts, engine)
log.info("Conteos en RDS primaria:\n%s", df_counts.to_string(index=False))

# Validaciones
EXPECTED = {
    "shops":              (1,    None),
    "product_catalog":    (1,    None),
    "forecasts":          (1,    None),
    "evaluation_metrics": (1,    None),
    "feedback":           (0,    0),
    "flagged_products":   (0,    0),
    "model_run_log":      (1,    None),
}

counts = dict(zip(df_counts["tabla"], df_counts["filas"]))
all_ok = True
for tabla, (lo, hi) in EXPECTED.items():
    n  = counts.get(tabla, 0)
    ok = (n >= lo) and (hi is None or n <= hi)
    symbol = "✓" if ok else "❌"
    log.info("  %s %-25s %8d filas", symbol, tabla, n)
    if not ok:
        all_ok = False

assert all_ok, "Hay tablas con conteos inesperados - revisa los logs"
log.info("✓ Todas las tablas verificadas correctamente")

# %% [markdown]
# ---
# ## 8. Verificación de la réplica de lectura

# %%
RDS_REPLICA_ENDPOINT = "itam-forecast-replica-150215480648.c63uaymyow80.us-east-1.rds.amazonaws.com"

if not RDS_REPLICA_ENDPOINT:
    log.info("Sin réplica configurada - saltando verificación (establece RDS_REPLICA_ENDPOINT si la creaste)")
else:
    try:
        engine_replica = create_engine(
            f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{RDS_REPLICA_ENDPOINT}:{DB_PORT}/{DB_NAME}"
        )

        with engine_replica.connect() as conn:
            n_replica  = conn.execute(text("SELECT COUNT(*) FROM forecasts")).scalar()
        n_primaria = counts["forecasts"]

        log.info("Réplica - forecasts primaria: %d | réplica: %d", n_primaria, n_replica)

        if n_replica < n_primaria:
            log.warning("Réplica aún sincronizando (%d/%d) - espera ~10s y re-ejecuta", n_replica, n_primaria)
        else:
            log.info("✓ Réplica sincronizada correctamente")

    except Exception as e:
        log.warning("No se pudo verificar la réplica: %s", e)

# %%
