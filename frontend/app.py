"""
1C Company — Plataforma de Pronóstico de Ventas
MVP v1.0
"""

import os
import json
import logging
from datetime import date
import boto3
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text, insert
from sqlalchemy.orm import Session

import plotly.graph_objects as go
from config import define_styles_app, render_itam_header


# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")

FORECAST_MONTH = date(2015, 11, 1)   # date_block_num 34 → noviembre 2015
FORECAST_LABEL = "Nov 2015"
MODEL_VERSION  = "v1.0"

# ── Conexión RDS ───────────────────────────────────────────────────────────────
def _build_engine(host: str):
    """Construye un engine SQLAlchemy para el host dado.
    Credenciales (user, password, dbname, port) desde env vars o Secrets Manager.
    El host se pasa explícitamente para distinguir primaria vs réplica.
    """
    port     = os.getenv("DB_PORT", "5432")
    dbname   = os.getenv("DB_NAME")
    user     = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")

    if not all([dbname, user, password]):
        secret_name = os.getenv("SECRET_NAME", "itam/rds/1c-forecast/credentials")
        region      = os.getenv("AWS_REGION", "us-east-1")
        client      = boto3.client("secretsmanager", region_name=region)
        secret      = json.loads(
            client.get_secret_value(SecretId=secret_name)["SecretString"]
        )
        dbname   = dbname   or secret.get("dbname", "")
        user     = user     or secret.get("username", "")
        password = password or secret.get("password", "")
        port     = port     or str(secret.get("port", 5432))

    return create_engine(
        f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{dbname}",
        pool_pre_ping=True,
    )


@st.cache_resource
def get_read_engine():
    """Réplica de lectura — SELECTs de Streamlit."""
    host = os.getenv("DB_HOST_REPLICA") or os.getenv("DB_HOST")
    if not host:
        st.error("Variable de entorno DB_HOST_REPLICA no definida.")
        st.stop()
    return _build_engine(host)


@st.cache_resource
def get_write_engine():
    """Primaria — INSERTs de feedback y flagged_products."""
    host = os.getenv("DB_HOST_PRIMARY") or os.getenv("DB_HOST")
    if not host:
        st.error("Variable de entorno DB_HOST_PRIMARY no definida.")
        st.stop()
    return _build_engine(host)


# ── Data loaders ───────────────────────────────────────────────────────────────
@st.cache_data(ttl=3600)
def load_global_kpis() -> dict:
    """KPIs globales para la barra superior: productos, tiendas, forecast total, RMSE."""
    df = pd.read_sql(
        """
        SELECT
            COUNT(DISTINCT f.item_id)                          AS n_productos,
            COUNT(DISTINCT f.shop_id)                          AS n_tiendas,
            ROUND(SUM(f.forecast_qty)::numeric, 0)             AS forecast_total,
            (SELECT ROUND(rmse::numeric, 4)
             FROM evaluation_metrics
             WHERE granularity = 'global' AND shop_id = -1
             LIMIT 1)                                          AS rmse
        FROM forecasts f
        """,
        get_read_engine(),
    )
    row = df.iloc[0]
    return {
        "n_productos":    int(row["n_productos"]),
        "n_tiendas":      int(row["n_tiendas"]),
        "forecast_total": int(row["forecast_total"]),
        "rmse":           float(row["rmse"]) if row["rmse"] is not None else None,
    }


@st.cache_data(ttl=3600)
def load_categories() -> pd.DataFrame:
    """Solo categorías que tienen al menos un forecast."""
    return pd.read_sql(
        """
        SELECT DISTINCT p.item_category_id, p.item_category_name
        FROM   product_catalog p
        JOIN   forecasts f ON p.item_id = f.item_id
        ORDER  BY p.item_category_name
        """,
        get_read_engine(),
    )


@st.cache_data(ttl=3600)
def load_products_by_category(category_id: int) -> pd.DataFrame:
    """Solo productos con forecast para la categoría seleccionada."""
    return pd.read_sql(
        """
        SELECT DISTINCT p.item_id, p.item_name
        FROM   product_catalog p
        JOIN   forecasts f ON p.item_id = f.item_id
        WHERE  p.item_category_id = %(cat)s
        ORDER  BY p.item_name
        """,
        get_read_engine(),
        params={"cat": int(category_id)},
    )


@st.cache_data(ttl=3600)
def load_all_stores_forecast(item_id: int) -> pd.DataFrame:
    """Forecast de todas las tiendas para un producto — tabla de desglose."""
    return pd.read_sql(
        """
        SELECT s.shop_id,
               s.shop_name                        AS tienda,
               ROUND(f.forecast_qty::numeric, 2)  AS forecast,
               ROUND(f.forecast_ic_lo::numeric, 2) AS ic_min,
               ROUND(f.forecast_ic_hi::numeric, 2) AS ic_max,
               ROUND(e.rmse::numeric, 2)           AS rmse
        FROM   forecasts f
        JOIN   shops           s ON f.shop_id = s.shop_id
        LEFT   JOIN evaluation_metrics e
               ON  e.shop_id = f.shop_id
               AND e.item_id = f.item_id
               AND e.granularity = 'item'
        WHERE  f.item_id = %(item)s
        ORDER  BY f.forecast_qty DESC
        """,
        get_read_engine(),
        params={"item": int(item_id)},
    )


@st.cache_data(ttl=3600)
def load_shops() -> pd.DataFrame:
    """Todas las tiendas (para formularios genéricos)."""
    return pd.read_sql(
        "SELECT shop_id, shop_name FROM shops ORDER BY shop_name",
        get_read_engine(),
    )


@st.cache_data(ttl=3600)
def load_shops_by_product(item_id: int) -> pd.DataFrame:
    """Solo tiendas que tienen forecast para el producto seleccionado."""
    return pd.read_sql(
        """
        SELECT DISTINCT s.shop_id, s.shop_name
        FROM   shops s
        JOIN   forecasts f ON s.shop_id = f.shop_id
        WHERE  f.item_id = %(item)s
        ORDER  BY s.shop_name
        """,
        get_read_engine(),
        params={"item": int(item_id)},
    )


@st.cache_data(ttl=3600)
def load_sales_history(shop_id: int, item_id: int) -> pd.DataFrame:
    """Ventas reales meses 22–33 para el gráfico de línea de tiempo."""
    return pd.read_sql(
        """
        SELECT date_block_num, item_cnt_month
        FROM   sales_history
        WHERE  shop_id = %(shop)s AND item_id = %(item)s
        ORDER  BY date_block_num
        """,
        get_read_engine(),
        params={"shop": int(shop_id), "item": int(item_id)},
    )


@st.cache_data(ttl=3600)
def load_sales_history_all_stores(item_id: int) -> pd.DataFrame:
    """Suma de ventas de todas las tiendas por mes para un producto."""
    return pd.read_sql(
        """
        SELECT date_block_num,
               SUM(item_cnt_month) AS item_cnt_month
        FROM   sales_history
        WHERE  item_id = %(item)s
        GROUP  BY date_block_num
        ORDER  BY date_block_num
        """,
        get_read_engine(),
        params={"item": int(item_id)},
    )


@st.cache_data(ttl=3600)
def load_forecast(shop_id: int, item_id: int) -> pd.DataFrame:
    return pd.read_sql(
        "SELECT forecast_qty, forecast_ic_lo, forecast_ic_hi, model_version "
        "FROM forecasts "
        "WHERE shop_id = %(shop)s AND item_id = %(item)s",
        get_read_engine(),
        params={"shop": int(shop_id), "item": int(item_id)},
    )


@st.cache_data(ttl=3600)
def load_global_metrics() -> pd.DataFrame:
    return pd.read_sql(
        "SELECT rmse, mae, mape, model_version "
        "FROM evaluation_metrics "
        "WHERE granularity = 'global' AND shop_id = -1 LIMIT 1",
        get_read_engine(),
    )


@st.cache_data(ttl=3600)
def load_metrics_by_category() -> pd.DataFrame:
    return pd.read_sql(
        """
        SELECT p.item_category_name            AS categoria,
               ROUND(AVG(e.rmse)::numeric, 4)  AS rmse_promedio,
               ROUND(AVG(e.mae)::numeric,  4)  AS mae_promedio,
               COUNT(*)                         AS n_pares
        FROM   evaluation_metrics e
        JOIN   product_catalog p ON e.item_id = p.item_id
        WHERE  e.granularity = 'item'
        GROUP  BY p.item_category_name
        ORDER  BY rmse_promedio DESC
        """,
        get_read_engine(),
    )


@st.cache_data(ttl=3600)
def load_eval_scatter(sample: int = 2000) -> pd.DataFrame:
    """Muestra de pares (actual_qty, forecast_qty, categoría) para scatter plot."""
    return pd.read_sql(
        """
        SELECT ROUND(e.actual_qty::numeric,  2) AS real,
               ROUND(e.forecast_qty::numeric, 2) AS forecast,
               p.item_category_name              AS categoria
        FROM   evaluation_metrics e
        JOIN   product_catalog p ON e.item_id = p.item_id
        WHERE  e.granularity = 'item'
          AND  e.actual_qty  IS NOT NULL
          AND  e.forecast_qty IS NOT NULL
        ORDER  BY RANDOM()
        LIMIT  %(n)s
        """,
        get_read_engine(),
        params={"n": sample},
    )


@st.cache_data(ttl=3600)
def load_top_error_products(n: int = 20) -> pd.DataFrame:
    return pd.read_sql(
        """
        SELECT p.item_name, p.item_category_name AS categoria,
               s.shop_name,
               ROUND(e.rmse::numeric, 4) AS rmse,
               ROUND(e.mae::numeric,  4) AS mae,
               ROUND(e.actual_qty::numeric, 2)   AS ventas_reales,
               ROUND(e.forecast_qty::numeric, 2)  AS forecast
        FROM   evaluation_metrics e
        JOIN   product_catalog p ON e.item_id  = p.item_id
        JOIN   shops           s ON e.shop_id  = s.shop_id
        WHERE  e.granularity = 'item' AND e.actual_qty > 0
        ORDER  BY e.rmse DESC
        LIMIT  %(n)s
        """,
        get_read_engine(),
        params={"n": n},
    )


@st.cache_data(ttl=60)
def load_flagged_products() -> pd.DataFrame:
    return pd.read_sql(
        """
        SELECT fp.flagged_id,
               s.shop_name                AS tienda,
               p.item_name                AS producto,
               p.item_category_name       AS categoria,
               fp.reason                  AS motivo,
               fp.flagged_at              AS fecha
        FROM   flagged_products fp
        JOIN   shops           s ON fp.shop_id = s.shop_id
        JOIN   product_catalog p ON fp.item_id = p.item_id
        ORDER  BY fp.flagged_at DESC
        """,
        get_read_engine(),
    )


@st.cache_data(ttl=3600)
def load_shops_by_category(category_id: int) -> pd.DataFrame:
    """Tiendas con al menos un forecast en la categoría dada."""
    return pd.read_sql(
        """
        SELECT DISTINCT s.shop_id, s.shop_name
        FROM   shops s
        JOIN   forecasts f      ON s.shop_id  = f.shop_id
        JOIN   product_catalog p ON f.item_id  = p.item_id
        WHERE  p.item_category_id = %(cat)s
        ORDER  BY s.shop_name
        """,
        get_read_engine(),
        params={"cat": int(category_id)},
    )


@st.cache_data(ttl=3600)
def load_forecast_aggregate(category_id=None, shop_id=None) -> pd.DataFrame:
    """Suma de forecasts filtrada por categoría y/o tienda. None = todos."""
    conds, params = [], {}
    if category_id is not None:
        conds.append("p.item_category_id = %(cat)s")
        params["cat"] = int(category_id)
    if shop_id is not None:
        conds.append("f.shop_id = %(shop)s")
        params["shop"] = int(shop_id)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    return pd.read_sql(
        f"""
        SELECT ROUND(SUM(f.forecast_qty)::numeric,    2) AS forecast_qty,
               ROUND(SUM(f.forecast_ic_lo)::numeric,  2) AS forecast_ic_lo,
               ROUND(SUM(f.forecast_ic_hi)::numeric,  2) AS forecast_ic_hi,
               COUNT(DISTINCT f.item_id)                  AS n_productos,
               COUNT(DISTINCT f.shop_id)                  AS n_tiendas
        FROM   forecasts f
        JOIN   product_catalog p ON f.item_id = p.item_id
        {where}
        """,
        get_read_engine(), params=params,
    )


@st.cache_data(ttl=3600)
def load_sales_history_aggregate(category_id=None, shop_id=None) -> pd.DataFrame:
    """Suma de ventas históricas por mes, filtrada por categoría y/o tienda."""
    conds, params = [], {}
    if category_id is not None:
        conds.append("p.item_category_id = %(cat)s")
        params["cat"] = int(category_id)
    if shop_id is not None:
        conds.append("sh.shop_id = %(shop)s")
        params["shop"] = int(shop_id)
    where  = ("WHERE " + " AND ".join(conds)) if conds else ""
    join   = "JOIN product_catalog p ON sh.item_id = p.item_id" if category_id is not None \
             else "LEFT JOIN product_catalog p ON sh.item_id = p.item_id"
    return pd.read_sql(
        f"""
        SELECT sh.date_block_num,
               SUM(sh.item_cnt_month) AS item_cnt_month
        FROM   sales_history sh
        {join}
        {where}
        GROUP  BY sh.date_block_num
        ORDER  BY sh.date_block_num
        """,
        get_read_engine(), params=params,
    )


@st.cache_data(ttl=3600)
def load_breakdown_by_category(shop_id=None) -> pd.DataFrame:
    """Forecast agregado por categoría (optionalmente para una tienda)."""
    conds, params = [], {}
    if shop_id is not None:
        conds.append("f.shop_id = %(shop)s")
        params["shop"] = int(shop_id)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    return pd.read_sql(
        f"""
        SELECT p.item_category_name                       AS categoria,
               ROUND(SUM(f.forecast_qty)::numeric, 2)    AS forecast,
               COUNT(DISTINCT f.item_id)                  AS productos,
               COUNT(DISTINCT f.shop_id)                  AS tiendas
        FROM   forecasts f
        JOIN   product_catalog p ON f.item_id = p.item_id
        {where}
        GROUP  BY p.item_category_name
        ORDER  BY forecast DESC
        """,
        get_read_engine(), params=params,
    )


@st.cache_data(ttl=3600)
def load_breakdown_by_store_for_category(category_id=None, shop_id=None) -> pd.DataFrame:
    """Forecast agregado por tienda (para una categoría dada)."""
    conds, params = [], {}
    if category_id is not None:
        conds.append("p.item_category_id = %(cat)s")
        params["cat"] = int(category_id)
    if shop_id is not None:
        conds.append("f.shop_id = %(shop)s")
        params["shop"] = int(shop_id)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    return pd.read_sql(
        f"""
        SELECT s.shop_name                                AS tienda,
               ROUND(SUM(f.forecast_qty)::numeric, 2)    AS forecast,
               COUNT(DISTINCT f.item_id)                  AS productos
        FROM   forecasts f
        JOIN   shops           s ON f.shop_id  = s.shop_id
        JOIN   product_catalog p ON f.item_id  = p.item_id
        {where}
        GROUP  BY s.shop_name
        ORDER  BY forecast DESC
        """,
        get_read_engine(), params=params,
    )


@st.cache_data(ttl=3600)
def load_top_products_for_selection(category_id=None, shop_id=None, n: int = 3) -> pd.DataFrame:
    """Top N productos por forecast para una combinación cat/tienda."""
    conds, params = [], {}
    if category_id is not None:
        conds.append("p.item_category_id = %(cat)s")
        params["cat"] = int(category_id)
    if shop_id is not None:
        conds.append("f.shop_id = %(shop)s")
        params["shop"] = int(shop_id)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    params["n"] = n
    return pd.read_sql(
        f"""
        SELECT p.item_name                                AS nombre,
               ROUND(SUM(f.forecast_qty)::numeric, 0)   AS forecast
        FROM   forecasts f
        JOIN   product_catalog p ON f.item_id = p.item_id
        {where}
        GROUP  BY p.item_name
        ORDER  BY forecast DESC
        LIMIT  %(n)s
        """,
        get_read_engine(), params=params,
    )


def insert_feedback(shop_id: int, item_id: int,
                    user_email: str, comment: str) -> None:
    with get_write_engine().begin() as conn:
        conn.execute(
            text("""
                INSERT INTO feedback (shop_id, item_id, user_email, comment, created_at)
                VALUES (:shop, :item, :email, :comment, NOW())
            """),
            {"shop": shop_id, "item": item_id,
             "email": user_email, "comment": comment},
        )


def insert_flagged(shop_id: int, item_id: int, reason: str) -> None:
    with get_write_engine().begin() as conn:
        conn.execute(
            text("""
                INSERT INTO flagged_products (shop_id, item_id, reason, flagged_at)
                VALUES (:shop, :item, :reason, NOW())
            """),
            {"shop": shop_id, "item": item_id, "reason": reason},
        )


# ── HTML helpers ───────────────────────────────────────────────────────────────
def _forecast_card_html(qty: float, ic_lo: float, ic_hi: float,
                        label: str, unit_text: str,
                        avg_fc: float | None = None) -> str:
    avg_row = ""
    if avg_fc is not None:
        avg_row = (
            '<div style="border-top:1px solid var(--border-color);margin-top:0.35rem;'
            'padding-top:0.35rem;display:flex;justify-content:space-between;align-items:baseline;">'
            '<span style="color:var(--muted-text);font-size:0.62rem;font-weight:700;'
            'letter-spacing:0.05em;text-transform:uppercase;">Promedio / tienda</span>'
            f'<span style="color:var(--text-color);font-size:0.95rem;font-weight:700;">{avg_fc:.0f} uds</span>'
            '</div>'
        )
    return f"""
    <div class="forecast-card" style="padding:0.65rem 0.9rem;">
        <div class="forecast-card-label" style="margin-bottom:0.25rem;font-size:0.62rem;">{label}</div>
        <div style="display:flex;align-items:baseline;gap:1.2rem;flex-wrap:wrap;">
            <div class="forecast-card-value" style="font-size:2rem;line-height:1.1;">{qty:.0f}</div>
            <div style="display:flex;gap:1.5rem;">
                <div><span class="ic-label" style="font-size:0.6rem;">Mín IC</span><br><span class="ic-value" style="font-size:1rem;">{ic_lo:.0f}</span></div>
                <div><span class="ic-label" style="font-size:0.6rem;">Máx IC</span><br><span class="ic-value" style="font-size:1rem;">{ic_hi:.0f}</span></div>
            </div>
        </div>
        <div class="forecast-card-unit" style="margin-top:0.1rem;margin-bottom:0.35rem;font-size:0.78rem;">{unit_text}</div>
        {avg_row}
    </div>
    """


def _detail_card_html(rows: list[tuple[str, str]]) -> str:
    rows_html = "".join(
        f'<div class="detail-row">'
        f'<span class="detail-key">{k}</span>'
        f'<span class="detail-val">{v}</span>'
        f'</div>'
        for k, v in rows
    )
    return f'<div class="detail-card" style="padding:0.9rem;"><div class="detail-card-label" style="margin-bottom:0.5rem;">Detalle</div>{rows_html}</div>'


def _render_history_forecast_table(df_history: pd.DataFrame, df_fc: pd.DataFrame) -> None:
    """Muestra la tabla de 1 fila con la celda de forecast resaltada en verde."""
    FC_COL     = block_to_label(34)
    FC_COL_LBL = f"{FC_COL} ★ FC"
    df_t = build_history_forecast_table(df_history, df_fc).rename(columns={FC_COL: FC_COL_LBL})

    def _highlight(col):
        if col.name == FC_COL_LBL:
            return ["background-color:rgba(0,122,94,0.12);color:#007A5E;font-weight:700"] * len(col)
        return [""] * len(col)

    styled = (
        df_t.style
        .format(lambda x: f"{x:.0f}" if pd.notna(x) else "—")
        .apply(_highlight, axis=0)
    )
    st.dataframe(styled, use_container_width=True, hide_index=True)


def _render_kpi_bar() -> None:
    """Barra de KPIs globales visible en todas las páginas."""
    kpis = load_global_kpis()
    rmse_txt = f"{kpis['rmse']:.4f}" if kpis["rmse"] else "—"
    st.markdown(
        f"""
        <div style="display:flex;gap:0;border:1px solid var(--border-color);
                    border-radius:6px;overflow:hidden;margin-bottom:1.25rem;
                    box-shadow:0 1px 4px rgba(0,0,0,0.06);">
            <div style="flex:1;padding:0.6rem 1rem;border-right:1px solid var(--border-color);">
                <div style="color:var(--muted-text);font-size:0.62rem;font-weight:700;
                            letter-spacing:0.08em;text-transform:uppercase;margin-bottom:0.15rem;">
                    Productos</div>
                <div style="color:var(--text-color);font-size:1.25rem;font-weight:800;
                            letter-spacing:-0.02em;">{kpis['n_productos']:,}</div>
            </div>
            <div style="flex:1;padding:0.6rem 1rem;border-right:1px solid var(--border-color);">
                <div style="color:var(--muted-text);font-size:0.62rem;font-weight:700;
                            letter-spacing:0.08em;text-transform:uppercase;margin-bottom:0.15rem;">
                    Tiendas</div>
                <div style="color:var(--text-color);font-size:1.25rem;font-weight:800;
                            letter-spacing:-0.02em;">{kpis['n_tiendas']:,}</div>
            </div>
            <div style="flex:1;padding:0.6rem 1rem;border-right:1px solid var(--border-color);
                        background:rgba(0,122,94,0.04);">
                <div style="color:var(--muted-text);font-size:0.62rem;font-weight:700;
                            letter-spacing:0.08em;text-transform:uppercase;margin-bottom:0.15rem;">
                    Forecast total · Nov 2015</div>
                <div style="color:var(--itam-green);font-size:1.25rem;font-weight:800;
                            letter-spacing:-0.02em;">{kpis['forecast_total']:,} uds</div>
            </div>
            <div style="flex:1;padding:0.6rem 1rem;">
                <div style="color:var(--muted-text);font-size:0.62rem;font-weight:700;
                            letter-spacing:0.08em;text-transform:uppercase;margin-bottom:0.15rem;">
                    RMSE global · Modelo {MODEL_VERSION}</div>
                <div style="color:var(--text-color);font-size:1.25rem;font-weight:800;
                            letter-spacing:-0.02em;">{rmse_txt}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _page_header(title: str, subtitle: str = "") -> None:
    """Título de página compacto con subtítulo inline a la derecha."""
    sub_html = (
        f'<span style="color:var(--muted-text);font-size:0.85rem;font-weight:400;'
        f'letter-spacing:0;margin-left:1rem;white-space:nowrap;">{subtitle}</span>'
        if subtitle else ""
    )
    st.markdown(
        f'<div style="display:flex;align-items:baseline;justify-content:space-between;'
        f'margin-top:-1.1rem;margin-bottom:1rem;flex-wrap:wrap;gap:0.25rem;">'
        f'<h1 style="font-size:2.2rem;margin:0;">{title}</h1>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def _section_label(text: str) -> None:
    st.markdown(
        f'<p style="color:var(--muted-text);font-size:0.68rem;font-weight:700;'
        f'letter-spacing:0.09em;text-transform:uppercase;margin-bottom:0.5rem;">{text}</p>',
        unsafe_allow_html=True,
    )


# ── Helpers ────────────────────────────────────────────────────────────────────
_ORIGIN = pd.Timestamp("2013-01-01")

def block_to_label(n: int) -> str:
    """date_block_num → 'Ene 2015' (español abreviado)."""
    _ES = ["Ene","Feb","Mar","Abr","May","Jun","Jul","Ago","Sep","Oct","Nov","Dic"]
    ts = _ORIGIN + pd.DateOffset(months=int(n))
    return f"{_ES[ts.month - 1]} {ts.year}"


def build_history_forecast_table(df_history: pd.DataFrame, df_fc: pd.DataFrame) -> pd.DataFrame:
    """
    Tabla de una sola fila: ventas históricas meses 22-33 + forecast en mes 34.
    NaN donde no hay dato (se formatea como '—').
    """
    BLOCK_START, BLOCK_FC = 22, 34
    blocks = list(range(BLOCK_START, BLOCK_FC + 1))
    labels = [block_to_label(b) for b in blocks]

    hist_map = (
        df_history.set_index("date_block_num")["item_cnt_month"].to_dict()
        if not df_history.empty else {}
    )
    fc_val = round(float(df_fc.iloc[0]["forecast_qty"]), 2) if not df_fc.empty else float("nan")

    row = {}
    for b, lbl in zip(blocks, labels):
        if b == BLOCK_FC:
            row[lbl] = fc_val
        elif b in hist_map:
            row[lbl] = round(float(hist_map[b]), 2)
        else:
            row[lbl] = float("nan")

    return pd.DataFrame([row])


# ── Gráfico de línea de tiempo ─────────────────────────────────────────────────
def build_forecast_chart(df_history: pd.DataFrame, df_fc: pd.DataFrame) -> go.Figure:
    """Línea de tiempo: ventas históricas (22-33) + forecast (34) con IC."""

    ITAM_GREEN      = "#007A5E"
    ITAM_GREEN_FILL = "rgba(0,122,94,0.12)"
    GREY            = "#6B778C"

    fig = go.Figure()

    # Rango completo de bloques visibles: 22-34
    BLOCK_START, BLOCK_HIST_END, BLOCK_FC = 22, 33, 34
    all_blocks  = list(range(BLOCK_START, BLOCK_FC + 1))
    tick_labels = [block_to_label(b) for b in all_blocks]

    eval_row = pd.DataFrame()   # referencia segura para bloque de forecast

    if not df_history.empty:
        # Rellenar meses faltantes con 0 para mostrar la línea completa
        all_months = pd.DataFrame({"date_block_num": range(BLOCK_START, BLOCK_FC)})
        df_full = all_months.merge(df_history, on="date_block_num", how="left")
        df_full["item_cnt_month"] = df_full["item_cnt_month"].fillna(0)

        hist     = df_full[df_full["date_block_num"] <= BLOCK_HIST_END]   # 22-33 continuo
        eval_row = df_full[df_full["date_block_num"] == BLOCK_HIST_END]

        # Ventas históricas (meses 22-33, línea continua)
        fig.add_trace(go.Scatter(
            x    = hist["date_block_num"],
            y    = hist["item_cnt_month"],
            mode = "lines+markers",
            name = "Ventas reales",
            line = dict(color=ITAM_GREEN, width=2),
            marker = dict(size=5),
        ))

        # Punto destacado mes 33 (eval) encima de la línea
        if not eval_row.empty:
            fig.add_trace(go.Scatter(
                x    = eval_row["date_block_num"],
                y    = eval_row["item_cnt_month"],
                mode = "markers",
                name = "Real (eval)",
                marker = dict(color=ITAM_GREEN, size=10, symbol="circle"),
            ))

    if not df_fc.empty:
        row      = df_fc.iloc[0]
        has_eval = not eval_row.empty
        x_fc = [BLOCK_HIST_END, BLOCK_FC] if has_eval else [BLOCK_FC]
        y_fc = [float(eval_row["item_cnt_month"].iloc[0]), float(row["forecast_qty"])] \
               if has_eval else [float(row["forecast_qty"])]

        # Línea punteada hacia forecast
        fig.add_trace(go.Scatter(
            x    = x_fc,
            y    = y_fc,
            mode = "lines",
            name = "Forecast",
            line = dict(color=GREY, width=2, dash="dot"),
            showlegend=False,
        ))

        RED = "#E53935"
        RED_FILL = "rgba(229,57,53,0.18)"

        # Punto forecast mes 34 con IC
        fig.add_trace(go.Scatter(
            x          = [BLOCK_FC, BLOCK_FC, BLOCK_FC],
            y          = [float(row["forecast_ic_hi"]), float(row["forecast_qty"]), float(row["forecast_ic_lo"])],
            mode       = "markers",
            name       = f"Forecast {block_to_label(BLOCK_FC)}: {row['forecast_qty']:.0f} uds",
            marker     = dict(
                color  = [RED_FILL, RED, RED_FILL],
                size   = [10, 14, 10],
                symbol = ["star", "star", "star"],
                line   = dict(color=RED, width=1),
            ),
        ))

        # Banda de IC
        fig.add_shape(type="rect",
            x0=BLOCK_FC - 0.15, x1=BLOCK_FC + 0.15,
            y0=float(row["forecast_ic_lo"]), y1=float(row["forecast_ic_hi"]),
            fillcolor=RED_FILL, line_width=0,
        )

    fig.update_layout(
        height        = 280,
        margin        = dict(l=0, r=0, t=10, b=0),
        paper_bgcolor = "white",
        plot_bgcolor  = "white",
        legend        = dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        xaxis         = dict(
            title      = "",
            tickmode   = "array",
            tickvals   = all_blocks,
            ticktext   = tick_labels,
            tickangle  = -45,
            gridcolor  = "#F0F0F0",
        ),
        yaxis = dict(title="Unidades", gridcolor="#F0F0F0", rangemode="tozero"),
    )
    return fig


# ── Navegación ─────────────────────────────────────────────────────────────────
PAGES = {
    "CONSULTA": [
        ("📈", "Pronóstico Puntual", "puntual"),
        ("📦", "Pronóstico Batch",   "batch"),
    ],
    "ANÁLISIS": [
        ("📊", "Evaluación de modelos", "evaluacion"),
    ],
    "OPERACIONES": [
        ("💬", "Feedback negocio",    "feedback"),
        ("🛠️", "Productos Problema", "problemas"),
    ],
}

if "page" not in st.session_state:
    st.session_state.page = "puntual"

# ── App ────────────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="ITAM — Pronóstico de Ventas · 1C Company",
    layout="wide",
)

define_styles_app()
render_itam_header()

# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown('<div class="sidebar-brand">1C Forecast App</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sidebar-brand-sub">Producto de datos · MLOps · ECS Fargate</div>',
        unsafe_allow_html=True,
    )
    st.markdown('<hr class="sidebar-divider">', unsafe_allow_html=True)

    for section, items in PAGES.items():
        st.markdown(f'<p class="nav-section-label">{section}</p>', unsafe_allow_html=True)
        for icon, label, key in items:
            is_active = st.session_state.page == key
            if st.button(
                f"{icon}  {label}",
                key=f"nav_{key}",
                use_container_width=True,
                type="primary" if is_active else "secondary",
            ):
                st.session_state.page = key
                st.rerun()

    st.markdown('<hr class="sidebar-divider">', unsafe_allow_html=True)
    st.markdown(
        f'<div class="sidebar-footer">'
        f"Streamlit · ECS Fargate<br>RDS PostgreSQL · Athena<br>"
        f"Modelo {MODEL_VERSION}"
        f"</div>",
        unsafe_allow_html=True,
    )

page = st.session_state.page


# ══════════════════════════════════════════════════════════════════════════════
# Página: Pronóstico Puntual
# ══════════════════════════════════════════════════════════════════════════════
if page == "puntual":
    _page_header("Pronóstico Puntual",
                 f"Demanda estimada para <strong>{FORECAST_LABEL}</strong> · Modelo {MODEL_VERSION}")
    _render_kpi_bar()

    ALL_CATS   = "— Todas las categorías —"
    ALL_PRODS  = "— Todos los productos —"
    ALL_STORES = "— Todas las tiendas —"

    col_filters, col_result = st.columns([1, 2])

    with col_filters:
        st.subheader("Filtros")

        # ── Categoría ──────────────────────────────────────────────────
        df_cats     = load_categories()
        cat_options = {ALL_CATS: None}
        cat_options.update(dict(zip(df_cats["item_category_name"], df_cats["item_category_id"])))
        selected_cat_name = st.selectbox("Categoría", list(cat_options.keys()), key="cat_tab1")
        selected_cat_id   = cat_options[selected_cat_name]

        # ── Producto (solo si hay categoría específica) ────────────────
        selected_prod_id   = None
        selected_prod_name = ALL_PRODS
        if selected_cat_id is not None:
            df_prods     = load_products_by_category(selected_cat_id)
            prod_options = {ALL_PRODS: None}
            prod_options.update(dict(zip(df_prods["item_name"], df_prods["item_id"])))
            selected_prod_name = st.selectbox("Producto", list(prod_options.keys()), key="prod_tab1")
            selected_prod_id   = prod_options[selected_prod_name]

        # ── Tienda (filtrada según nivel de detalle) ───────────────────
        if selected_prod_id is not None:
            df_shops_filt = load_shops_by_product(selected_prod_id)
        elif selected_cat_id is not None:
            df_shops_filt = load_shops_by_category(selected_cat_id)
        else:
            df_shops_filt = load_shops()

        shop_options = {ALL_STORES: None}
        shop_options.update(dict(zip(df_shops_filt["shop_name"], df_shops_filt["shop_id"])))
        selected_shop_name = st.selectbox("Tienda", list(shop_options.keys()), key="shop_tab1")
        selected_shop_id   = shop_options[selected_shop_name]

        # ── Insight contextual ─────────────────────────────────────────
        st.markdown("<br>", unsafe_allow_html=True)

        if selected_cat_id is not None and selected_shop_id is not None:
            insight_label = f"Top productos · {selected_cat_name[:20]}"
            df_ins = load_top_products_for_selection(selected_cat_id, selected_shop_id)
            insight_rows = [(r["nombre"][:28], f"{int(r['forecast'])} uds") for _, r in df_ins.iterrows()]
        elif selected_cat_id is not None:
            insight_label = f"Top tiendas · {selected_cat_name[:22]}"
            df_ins = load_breakdown_by_store_for_category(selected_cat_id).head(3)
            insight_rows = [(r["tienda"][:28], f"{int(r['forecast'])} uds") for _, r in df_ins.iterrows()]
        elif selected_shop_id is not None:
            insight_label = f"Top categorías · {selected_shop_name[:18]}"
            df_ins = load_breakdown_by_category(selected_shop_id).head(3)
            insight_rows = [(r["categoria"][:28], f"{int(r['forecast'])} uds") for _, r in df_ins.iterrows()]
        else:
            insight_label = "Top categorías · Catálogo"
            df_ins = load_breakdown_by_category().head(3)
            insight_rows = [(r["categoria"][:28], f"{int(r['forecast'])} uds") for _, r in df_ins.iterrows()]

        if insight_rows:
            st.markdown(
                f'<p style="color:var(--muted-text);font-size:0.65rem;font-weight:700;'
                f'letter-spacing:0.09em;text-transform:uppercase;margin-bottom:0.4rem;">'
                f'{insight_label}</p>',
                unsafe_allow_html=True,
            )
            for name, val in insight_rows:
                st.markdown(
                    f'<div style="display:flex;justify-content:space-between;'
                    f'padding:0.3rem 0;border-bottom:1px solid var(--border-color);'
                    f'font-size:0.82rem;">'
                    f'<span style="color:var(--text-color);overflow:hidden;text-overflow:ellipsis;'
                    f'white-space:nowrap;max-width:65%;">{name}</span>'
                    f'<span style="color:var(--itam-green);font-weight:700;white-space:nowrap;">{val}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

    # ── Columna de resultados ───────────────────────────────────────────────
    with col_result:

        # ════════════════════════════════════════════════════════════════
        # CASOS 5 & 6 — producto específico seleccionado
        # ════════════════════════════════════════════════════════════════
        if selected_prod_id is not None:
            df_stores = load_all_stores_forecast(selected_prod_id)

            if df_stores.empty:
                st.warning("No hay pronóstico disponible para este producto.")
            else:
                # Determinar fc y historial según tienda
                if selected_shop_id is None:
                    # Caso 5: producto + todas las tiendas
                    total_fc    = float(df_stores["forecast"].sum())
                    total_lo    = float(df_stores["ic_min"].sum())
                    total_hi    = float(df_stores["ic_max"].sum())
                    avg_fc      = total_fc / len(df_stores)
                    df_fc_used  = pd.DataFrame([{"forecast_qty": total_fc,
                                                 "forecast_ic_lo": total_lo,
                                                 "forecast_ic_hi": total_hi,
                                                 "model_version": MODEL_VERSION}])
                    df_hist_used = load_sales_history_all_stores(selected_prod_id)
                    card_label   = f"Todas las tiendas · {FORECAST_LABEL}"
                    card_unit    = f"unidades totales · {len(df_stores)} tiendas"
                else:
                    # Caso 6: producto + tienda específica
                    df_fc_used = load_forecast(selected_shop_id, selected_prod_id)
                    if df_fc_used.empty:
                        st.warning("No hay pronóstico para esta combinación.")
                        st.stop()
                    r          = df_fc_used.iloc[0]
                    total_fc   = float(r["forecast_qty"])
                    total_lo   = float(r["forecast_ic_lo"])
                    total_hi   = float(r["forecast_ic_hi"])
                    avg_fc     = None
                    df_hist_used = load_sales_history(selected_shop_id, selected_prod_id)
                    card_label   = f"Unidades Forecast · {FORECAST_LABEL}"
                    card_unit    = "unidades estimadas"

                # Cards
                c_fc, c_det = st.columns(2)
                with c_fc:
                    st.markdown(
                        _forecast_card_html(total_fc, total_lo, total_hi,
                                            card_label, card_unit, avg_fc),
                        unsafe_allow_html=True,
                    )
                with c_det:
                    tienda_val = (
                        f"{len(df_stores)} tiendas con forecast"
                        if selected_shop_id is None
                        else f'{selected_shop_name} <span style="color:var(--muted-text);font-weight:400;font-size:0.8rem;">#{selected_shop_id}</span>'
                    )
                    # RMSE del par específico (solo Caso 6)
                    detail_rows = [
                        ("Categoría", f'{selected_cat_name} <span style="color:var(--muted-text);font-weight:400;font-size:0.8rem;">#{selected_cat_id}</span>'),
                        ("Producto",  f'{selected_prod_name} <span style="color:var(--muted-text);font-weight:400;font-size:0.8rem;">#{selected_prod_id}</span>'),
                        ("Tienda",    tienda_val),
                        ("Modelo",    MODEL_VERSION),
                    ]
                    if selected_shop_id is not None:
                        rmse_row = df_stores[df_stores["shop_id"] == selected_shop_id]["rmse"]
                        if not rmse_row.empty and pd.notna(rmse_row.iloc[0]):
                            detail_rows.append(("RMSE (eval)", f'{rmse_row.iloc[0]:.4f}'))
                    st.markdown(
                        _detail_card_html(detail_rows),
                        unsafe_allow_html=True,
                    )

                # Gráfico + tabla de serie temporal
                st.markdown("---")
                _section_label("Tendencia — Últimos 12 meses + Forecast")
                fig = build_forecast_chart(df_hist_used, df_fc_used)
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
                _section_label("Datos históricos y pronosticados")
                _render_history_forecast_table(df_hist_used, df_fc_used)

                # Desglose por tienda
                st.markdown("---")
                _section_label(f"Desglose por tienda — {selected_prod_name}")

                def highlight_store(row):
                    color = (
                        "background-color: rgba(0,122,94,0.08); font-weight:600"
                        if (selected_shop_id is not None and row["shop_id"] == selected_shop_id)
                        else ""
                    )
                    return [color] * len(row)

                st.dataframe(
                    df_stores.style.apply(highlight_store, axis=1),
                    use_container_width=True, hide_index=True,
                    column_config={
                        "shop_id":  None,
                        "tienda":   st.column_config.TextColumn("Tienda"),
                        "forecast": st.column_config.NumberColumn("Forecast", format="%.0f uds"),
                        "ic_min":   st.column_config.NumberColumn("Mín IC",   format="%.0f"),
                        "ic_max":   st.column_config.NumberColumn("Máx IC",   format="%.0f"),
                        "rmse":     st.column_config.NumberColumn("RMSE",     format="%.2f"),
                    },
                )

        # ════════════════════════════════════════════════════════════════
        # CASOS 1-4 — sin producto específico (agregación por nivel)
        # ════════════════════════════════════════════════════════════════
        else:
            df_agg = load_forecast_aggregate(selected_cat_id, selected_shop_id)

            if df_agg.empty or df_agg["forecast_qty"].isna().all():
                st.warning("No hay pronósticos disponibles para esta selección.")
            else:
                agg      = df_agg.iloc[0]
                total_fc = float(agg["forecast_qty"])
                total_lo = float(agg["forecast_ic_lo"])
                total_hi = float(agg["forecast_ic_hi"])
                n_prod   = int(agg["n_productos"])
                n_shops  = int(agg["n_tiendas"])
                avg_fc   = total_fc / n_shops if n_shops else 0.0

                # Etiquetas según combinación
                cat_lbl   = selected_cat_name  if selected_cat_id   is not None else "Todas las categorías"
                shop_lbl  = selected_shop_name if selected_shop_id  is not None else "Todas las tiendas"
                card_unit = f"{n_prod} productos · {n_shops} tiendas"

                c_fc, c_det = st.columns(2)
                with c_fc:
                    st.markdown(
                        _forecast_card_html(total_fc, total_lo, total_hi,
                                            f"{cat_lbl} · {FORECAST_LABEL}",
                                            card_unit,
                                            avg_fc if selected_shop_id is None else None),
                        unsafe_allow_html=True,
                    )
                with c_det:
                    st.markdown(
                        _detail_card_html([
                            ("Categoría", cat_lbl),
                            ("Producto",  ALL_PRODS),
                            ("Tienda",    shop_lbl),
                            ("Modelo",    MODEL_VERSION),
                        ]),
                        unsafe_allow_html=True,
                    )

                # Gráfico + tabla
                df_hist_agg = load_sales_history_aggregate(selected_cat_id, selected_shop_id)
                df_fc_agg   = pd.DataFrame([{"forecast_qty": total_fc,
                                              "forecast_ic_lo": total_lo,
                                              "forecast_ic_hi": total_hi,
                                              "model_version": MODEL_VERSION}])
                st.markdown("---")
                _section_label(f"Tendencia — Últimos 12 meses + Forecast ({cat_lbl})")
                fig_agg = build_forecast_chart(df_hist_agg, df_fc_agg)
                st.plotly_chart(fig_agg, use_container_width=True, config={"displayModeBar": False})
                _section_label("Datos históricos y pronosticados")
                _render_history_forecast_table(df_hist_agg, df_fc_agg)

                # Tabla de desglose según nivel
                st.markdown("---")
                if selected_cat_id is None:
                    # Casos 1 & 2: desglose por categoría
                    _section_label(f"Desglose por categoría — {shop_lbl}")
                    df_bk = load_breakdown_by_category(selected_shop_id)
                    st.dataframe(
                        df_bk, use_container_width=True, hide_index=True,
                        column_config={
                            "categoria": st.column_config.TextColumn("Categoría"),
                            "forecast":  st.column_config.NumberColumn("Forecast", format="%.0f uds"),
                            "productos": st.column_config.NumberColumn("Productos"),
                            "tiendas":   st.column_config.NumberColumn("Tiendas"),
                        },
                    )
                else:
                    # Casos 3 & 4: desglose por tienda (dentro de la categoría)
                    _section_label(f"Desglose por tienda — {cat_lbl}")
                    df_bk = load_breakdown_by_store_for_category(selected_cat_id, selected_shop_id)
                    st.dataframe(
                        df_bk, use_container_width=True, hide_index=True,
                        column_config={
                            "tienda":    st.column_config.TextColumn("Tienda"),
                            "forecast":  st.column_config.NumberColumn("Forecast", format="%.0f uds"),
                            "productos": st.column_config.NumberColumn("Productos"),
                        },
                    )


# ══════════════════════════════════════════════════════════════════════════════
# Página: Pronóstico Batch
# ══════════════════════════════════════════════════════════════════════════════
elif page == "batch":
    _page_header("Pronóstico Batch", "Genera pronósticos para grupos de productos o pares específicos.")

    def _show_batch_results(df_result: pd.DataFrame, filename: str) -> None:
        """Muestra resultados batch con métricas y botón de descarga."""
        total_fc = df_result["forecast_qty"].sum()
        col_m1, col_m2, col_m3 = st.columns(3)
        col_m1.metric("Pronósticos encontrados", f"{len(df_result):,}")
        col_m2.metric("Forecast total (uds)", f"{total_fc:,.0f}")
        col_m3.metric("Productos únicos", f"{df_result['item_id'].nunique():,}")

        df_display = df_result.drop(columns=["shop_id", "item_id"], errors="ignore")

        st.dataframe(
            df_display,
            use_container_width=True, hide_index=True,
            column_config={
                "shop_name":          st.column_config.TextColumn("Tienda"),
                "item_name":          st.column_config.TextColumn("Producto"),
                "item_category_name": st.column_config.TextColumn("Categoría"),
                "forecast_qty":       st.column_config.NumberColumn("Forecast", format="%.0f"),
                "forecast_ic_lo":     st.column_config.NumberColumn("Mín IC",   format="%.0f"),
                "forecast_ic_hi":     st.column_config.NumberColumn("Máx IC",   format="%.0f"),
                "model_version":      st.column_config.TextColumn("Modelo"),
            },
        )
        st.download_button(
            "⬇ Descargar CSV",
            data=df_result.to_csv(index=False).encode("utf-8"),
            file_name=filename,
            mime="text/csv",
            type="primary",
        )

    tab_sel, tab_csv = st.tabs(["📂  Por selección", "📄  Por CSV"])

    # ── Modo 1: selección por filtros ─────────────────────────────────────────
    with tab_sel:
        st.markdown("Selecciona una **categoría** y/o **tienda** para exportar todos sus pronósticos.")

        df_cats_b  = load_categories()
        df_shops_b = load_shops()

        ALL_B = "— Todos —"
        cat_opts_b  = {ALL_B: None}
        cat_opts_b.update(dict(zip(df_cats_b["item_category_name"], df_cats_b["item_category_id"])))
        shop_opts_b = {ALL_B: None}
        shop_opts_b.update(dict(zip(df_shops_b["shop_name"], df_shops_b["shop_id"])))

        col_b1, col_b2 = st.columns(2)
        with col_b1:
            sel_cat_b_name = st.selectbox("Categoría", list(cat_opts_b.keys()), key="batch_cat")
            sel_cat_b_id   = cat_opts_b[sel_cat_b_name]
        with col_b2:
            sel_shop_b_name = st.selectbox("Tienda", list(shop_opts_b.keys()), key="batch_shop")
            sel_shop_b_id   = shop_opts_b[sel_shop_b_name]

        # Resumen de lo que se va a consultar
        scope_parts = []
        if sel_cat_b_id  is not None: scope_parts.append(f"categoría **{sel_cat_b_name}**")
        if sel_shop_b_id is not None: scope_parts.append(f"tienda **{sel_shop_b_name}**")
        scope_txt = " · ".join(scope_parts) if scope_parts else "**todo el catálogo**"
        st.caption(f"Se exportarán los pronósticos de {scope_txt} para {FORECAST_LABEL}.")

        if st.button("Generar pronóstico batch", key="btn_batch_sel", type="primary"):
            conds_b, params_b = [], {}
            if sel_cat_b_id is not None:
                conds_b.append("p.item_category_id = %(cat)s")
                params_b["cat"] = int(sel_cat_b_id)
            if sel_shop_b_id is not None:
                conds_b.append("f.shop_id = %(shop)s")
                params_b["shop"] = int(sel_shop_b_id)
            where_b = ("WHERE " + " AND ".join(conds_b)) if conds_b else ""

            with st.spinner("Consultando pronósticos…"):
                df_batch = pd.read_sql(
                    f"""
                    SELECT f.shop_id, f.item_id,
                           s.shop_name, p.item_name, p.item_category_name,
                           ROUND(f.forecast_qty::numeric,    2) AS forecast_qty,
                           ROUND(f.forecast_ic_lo::numeric,  2) AS forecast_ic_lo,
                           ROUND(f.forecast_ic_hi::numeric,  2) AS forecast_ic_hi,
                           f.model_version
                    FROM   forecasts f
                    JOIN   shops           s ON f.shop_id = s.shop_id
                    JOIN   product_catalog p ON f.item_id = p.item_id
                    {where_b}
                    ORDER  BY f.forecast_qty DESC
                    """,
                    get_read_engine(), params=params_b,
                )

            if df_batch.empty:
                st.warning("No se encontraron pronósticos para esta selección.")
            else:
                fname = f"batch_{sel_cat_b_name.replace(' ','_') if sel_cat_b_id else 'catalogo'}_{FORECAST_LABEL.replace(' ','_')}.csv"
                st.success(f"✓ Listo — {len(df_batch):,} pronósticos generados")
                _show_batch_results(df_batch, fname)

    # ── Modo 2: upload CSV ────────────────────────────────────────────────────
    with tab_csv:
        st.markdown("Sube un CSV con columnas **shop_id** e **item_id** para consultar pares específicos.")

        df_example = pd.DataFrame({"shop_id": [0, 1, 2], "item_id": [30, 31, 32]})
        st.download_button(
            "⬇ Descargar CSV de ejemplo",
            data=df_example.to_csv(index=False).encode("utf-8"),
            file_name="ejemplo_batch.csv",
            mime="text/csv",
        )

        uploaded_file = st.file_uploader("Sube tu CSV", type=["csv"], key="batch_upload")

        if uploaded_file is not None:
            try:
                df_input = pd.read_csv(uploaded_file)
                df_input.columns = [c.lower().strip() for c in df_input.columns]

                if not {"shop_id", "item_id"}.issubset(df_input.columns):
                    st.error("El CSV debe tener las columnas `shop_id` e `item_id`.")
                else:
                    st.caption(f"**{len(df_input):,} pares** cargados.")
                    st.dataframe(df_input.head(), use_container_width=True)

                    if st.button("Obtener pronósticos", key="btn_batch_csv"):
                        try:
                            df_input["shop_id"] = df_input["shop_id"].astype(int)
                            df_input["item_id"] = df_input["item_id"].astype(int)
                        except (ValueError, TypeError):
                            st.error("shop_id e item_id deben ser enteros.")
                            st.stop()

                        placeholders = ",".join(
                            [f"({s},{i})" for s, i in
                             zip(df_input["shop_id"].tolist(), df_input["item_id"].tolist())]
                        )
                        with st.spinner("Consultando pronósticos…"):
                            df_result = pd.read_sql(
                                f"""
                                SELECT f.shop_id, f.item_id,
                                       s.shop_name, p.item_name, p.item_category_name,
                                       ROUND(f.forecast_qty::numeric,    2) AS forecast_qty,
                                       ROUND(f.forecast_ic_lo::numeric,  2) AS forecast_ic_lo,
                                       ROUND(f.forecast_ic_hi::numeric,  2) AS forecast_ic_hi,
                                       f.model_version
                                FROM   forecasts f
                                JOIN   shops           s ON f.shop_id = s.shop_id
                                JOIN   product_catalog p ON f.item_id = p.item_id
                                WHERE  (f.shop_id, f.item_id) IN ({placeholders})
                                ORDER  BY f.forecast_qty DESC
                                """,
                                get_read_engine(),
                            )

                        if df_result.empty:
                            st.warning("No se encontraron pronósticos para los pares enviados.")
                        else:
                            st.success(f"✓ {len(df_result):,} pronósticos encontrados")
                            _show_batch_results(
                                df_result,
                                f"batch_csv_{FORECAST_LABEL.replace(' ','_')}.csv",
                            )
            except Exception as e:
                st.error(f"Error procesando el archivo: {e}")
        else:
            st.info("Sube un CSV para generar pronósticos en batch.")


# ══════════════════════════════════════════════════════════════════════════════
# Página: Feedback negocio
# ══════════════════════════════════════════════════════════════════════════════
elif page == "feedback":
    _page_header("Feedback negocio", "Captura observaciones sobre pronósticos que no parecen correctos.")

    df_cats3  = load_categories()
    df_shops3 = load_shops()

    cat_opts3  = dict(zip(df_cats3["item_category_name"],  df_cats3["item_category_id"]))
    shop_opts3 = dict(zip(df_shops3["shop_name"], df_shops3["shop_id"]))

    with st.form("feedback_form", clear_on_submit=True):
        user_email = st.text_input("Tu correo electrónico")

        col_a, col_b = st.columns(2)
        with col_a:
            cat_name3  = st.selectbox("Categoría", list(cat_opts3.keys()),  key="cat_fb")
        with col_b:
            shop_name3 = st.selectbox("Tienda",    list(shop_opts3.keys()), key="shop_fb")

        cat_id3  = cat_opts3[cat_name3]
        df_p3    = load_products_by_category(cat_id3)
        prod_opts3 = dict(zip(df_p3["item_name"], df_p3["item_id"]))
        prod_name3 = st.selectbox("Producto", list(prod_opts3.keys()), key="prod_fb")
        prod_id3   = prod_opts3[prod_name3]
        shop_id3   = shop_opts3[shop_name3]

        comment = st.text_area("Observación", placeholder="Describe el problema con el pronóstico...")

        flag_product = st.checkbox("Marcar este producto como problemático")

        submitted = st.form_submit_button("Guardar feedback")

        if submitted:
            if not user_email or not comment:
                st.warning("Por favor completa correo y observación.")
            else:
                try:
                    insert_feedback(shop_id3, prod_id3, user_email, comment)
                    if flag_product:
                        insert_flagged(shop_id3, prod_id3, comment[:500])
                        st.success(f"✓ Feedback guardado y producto marcado como problemático.")
                    else:
                        st.success("✓ Feedback guardado correctamente.")
                    # Invalidar caché de flagged
                    load_flagged_products.clear()
                except Exception as e:
                    st.error(f"Error al guardar: {e}")


# ══════════════════════════════════════════════════════════════════════════════
# Página: Productos Problema
# ══════════════════════════════════════════════════════════════════════════════
elif page == "problemas":
    _page_header("Productos Problema", "Productos marcados por el equipo de negocio como problemáticos.")

    if st.button("🔄 Actualizar lista", key="refresh_flagged"):
        load_flagged_products.clear()

    df_flagged = load_flagged_products()

    if df_flagged.empty:
        st.info("No hay productos marcados como problemáticos.")
    else:
        st.metric("Total de productos marcados", len(df_flagged))
        st.dataframe(
            df_flagged.drop(columns=["flagged_id"]),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "⬇ Descargar lista",
            data=df_flagged.to_csv(index=False).encode("utf-8"),
            file_name="productos_problema.csv",
            mime="text/csv",
        )


# ══════════════════════════════════════════════════════════════════════════════
# Página: Evaluación de modelos
# ══════════════════════════════════════════════════════════════════════════════
elif page == "evaluacion":
    _page_header("Evaluación de modelos", f"Métricas sobre mes de evaluación (mes 33) · Modelo {MODEL_VERSION}")

    # KPIs globales
    df_global = load_global_metrics()
    if not df_global.empty:
        g = df_global.iloc[0]
        st.subheader("Métricas globales")
        c1, c2, c3 = st.columns(3)
        c1.metric("RMSE", f"{g['rmse']:.4f}")
        c2.metric("MAE",  f"{g['mae']:.4f}")
        c3.metric("MAPE", f"{g['mape']*100:.1f}%")
        st.caption(
            "RMSE naive baseline: **1.3300** · "
            f"Mejora vs naive: **{(1.3300 - g['rmse']) / 1.3300 * 100:.1f}%**"
        )

    st.divider()

    # ── Scatter: Forecast vs Real ─────────────────────────────────────────────
    st.subheader("Forecast vs Ventas Reales")
    st.caption("Cada punto es un par tienda-producto en el mes de evaluación (Oct 2015). "
               "La línea diagonal representa predicción perfecta.")

    df_scatter = load_eval_scatter(2000)
    if not df_scatter.empty:
        max_val = float(max(df_scatter["real"].max(), df_scatter["forecast"].max())) * 1.05

        fig_sc = go.Figure()

        # Línea de predicción perfecta
        fig_sc.add_trace(go.Scatter(
            x=[0, max_val], y=[0, max_val],
            mode="lines",
            name="Predicción perfecta",
            line=dict(color="#CCCCCC", width=1.5, dash="dash"),
            showlegend=True,
        ))

        # Puntos por categoría
        for cat in df_scatter["categoria"].unique():
            df_cat = df_scatter[df_scatter["categoria"] == cat]
            fig_sc.add_trace(go.Scatter(
                x=df_cat["real"],
                y=df_cat["forecast"],
                mode="markers",
                name=cat,
                marker=dict(size=4, opacity=0.55),
            ))

        fig_sc.update_layout(
            height=400,
            margin=dict(l=0, r=0, t=10, b=0),
            paper_bgcolor="white",
            plot_bgcolor="white",
            xaxis=dict(title="Ventas Reales (unidades)", gridcolor="#F0F0F0", rangemode="tozero"),
            yaxis=dict(title="Forecast (unidades)",      gridcolor="#F0F0F0", rangemode="tozero"),
            legend=dict(orientation="v", x=1.01, y=1),
        )
        st.plotly_chart(fig_sc, use_container_width=True, config={"displayModeBar": False})

    st.divider()

    # ── Bar chart: RMSE por categoría ─────────────────────────────────────────
    st.subheader("RMSE promedio por categoría")
    df_cat_metrics = load_metrics_by_category()
    if not df_cat_metrics.empty:
        df_sorted = df_cat_metrics.sort_values("rmse_promedio", ascending=True)
        fig_bar = go.Figure(go.Bar(
            x=df_sorted["rmse_promedio"],
            y=df_sorted["categoria"],
            orientation="h",
            marker_color="#007A5E",
            text=df_sorted["rmse_promedio"].apply(lambda v: f"{v:.4f}"),
            textposition="outside",
        ))
        fig_bar.update_layout(
            height=max(300, len(df_sorted) * 28),
            margin=dict(l=0, r=60, t=10, b=0),
            paper_bgcolor="white",
            plot_bgcolor="white",
            xaxis=dict(title="RMSE promedio", gridcolor="#F0F0F0"),
            yaxis=dict(title=""),
        )
        st.plotly_chart(fig_bar, use_container_width=True, config={"displayModeBar": False})

        with st.expander("Ver tabla detallada"):
            st.dataframe(
                df_cat_metrics,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "rmse_promedio": st.column_config.NumberColumn("RMSE Promedio", format="%.4f"),
                    "mae_promedio":  st.column_config.NumberColumn("MAE Promedio",  format="%.4f"),
                    "n_pares":       st.column_config.NumberColumn("Pares Shop-Item"),
                },
            )

    st.divider()

    # Top productos con mayor error
    st.subheader("Top 20 pares con mayor error")
    n_top = st.slider("Número de pares a mostrar", 5, 50, 20, key="top_n")
    df_top = load_top_error_products(n_top)
    if not df_top.empty:
        st.dataframe(
            df_top,
            use_container_width=True,
            hide_index=True,
            column_config={
                "rmse":          st.column_config.NumberColumn("RMSE",     format="%.4f"),
                "mae":           st.column_config.NumberColumn("MAE",      format="%.4f"),
                "ventas_reales": st.column_config.NumberColumn("Real",     format="%.1f"),
                "forecast":      st.column_config.NumberColumn("Forecast", format="%.1f"),
            },
        )
        st.download_button(
            "⬇ Descargar métricas",
            data=df_top.to_csv(index=False).encode("utf-8"),
            file_name="metricas_top_error.csv",
            mime="text/csv",
        )
