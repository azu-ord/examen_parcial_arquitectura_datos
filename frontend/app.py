"""
Proof of concept application for house prices estimation.

Version 0.0.0
"""

from io import StringIO
import pickle
import streamlit as st
import pandas as pd
from great_tables import GT

from config import define_styles_app, render_itam_header

# --- setup
NEIGHBORHOODS = [
    "Blmngtn",
    "Blueste",
    "BrDale",
    "BrkSide",
    "ClearCr",
    "CollgCr",
    "Crawfor",
    "Edwards",
    "Gilbert",
    "IDOTRR",
    "MeadowV",
    "Mitchel",
    "NAmes",
    "NPkVill",
    "NWAmes",
    "NoRidge",
    "NridgHt",
    "OldTown",
    "SWISU",
    "Sawyer",
    "SawyerW",
    "Somerst",
    "StoneBr",
    "Timber",
    "Veenker",
]

# --- Read data
df_predictions_by_neighborhood = pd.read_parquet(
    "data/analysis/predictions/price_preds_by_neighboorhood.parquet"
)

################################# App #################################
st.set_page_config(
    page_title="ITAM - MGE - Predict Future Sales - Arquitectura de Datos",
    layout="wide"
)

define_styles_app()
render_itam_header()

tab1, tab2, tab3, tab4, tab5 = st.tabs(
    [
        "📈 Pronóstico Puntual",
        "📈 Pronóstico Batch",
        "💬 Feedback negocio",
        "🛠️ Productos Problema",
        "📊 Evaluación de modelos",
    ]
)

# ── Tab 1: Pronóstico Puntual ─────────────────────────────────────────────────
# VP Planeación / Líder BI: filtrar y ver proyección en segundos
with tab1:
    st.header("Pronóstico Puntual")

    subtab_naive, subtab_lr = st.tabs(["Modelo Naive", "Modelo LR"])

    with subtab_naive:
        st.subheader("Predicción por vecindario (Naive)")
        selected_neighborhood = st.selectbox(
            label="Neighborhood",
            options=NEIGHBORHOODS,
            index=0,
            placeholder="Select a neighborhood",
            key="neighborhood_tab1",
        )
        estimated_price = float(
            df_predictions_by_neighborhood.query(
                "neighborhood == @selected_neighborhood"
            )["price"].values[0]
        )
        st.metric("Estimated Price", f"$ {estimated_price}")

    with subtab_lr:
        st.subheader("Predicción en tiempo real (LR)")
        neighborhood = st.selectbox(
            label="Neighborhood",
            options=NEIGHBORHOODS,
            index=0,
            placeholder="Select a neighborhood",
            key="neighborhood_tab1_lr",
        )
        lotarea = st.number_input("Lot Area", format="%f", value=9600.0, step=1.0)
        bedrooms = st.number_input("Bedrooms", format="%f", step=1.0, value=1.0)
        fullbath = st.number_input("Full Baths", format="%f", step=1.0, value=1.0)
        halfbath = st.number_input("Half Baths", format="%f", step=1.0, value=0.0)
        garagecars = st.number_input("Garage Cars", format="%f", step=1.0, value=0.0)

        user_entry = pd.DataFrame(
            [
                {
                    "neighborhood": neighborhood,
                    "lotarea": lotarea,
                    "bedroomabvgr": bedrooms,
                    "fullbath": fullbath,
                    "halfbath": halfbath,
                    "garagecars": garagecars,
                }
            ]
        )

        with open("artifacts/m1_lr/model.pkl", "rb") as f:
            m1_lr = pickle.load(f)
        with open("artifacts/m1_lr/ohe.pkl", "rb") as f:
            m1_lr_ohe = pickle.load(f)

        m1_lr_ohe_cols = m1_lr_ohe.get_feature_names_out(["neighborhood"])
        X_user_entry = pd.concat(
            [
                user_entry.select_dtypes("number").reset_index(drop=True),
                pd.DataFrame(
                    m1_lr_ohe.transform(user_entry[["neighborhood"]]),
                    columns=m1_lr_ohe_cols,
                ),
            ],
            axis=1,
        )
        m1_lr_rt_inference = m1_lr.predict(X_user_entry)[0]
        st.metric("Estimated Price", f"$ {m1_lr_rt_inference}")

# ── Tab 2: Pronóstico Batch ───────────────────────────────────────────────────
# Director de Finanzas: generar archivo con pronósticos de todo el catálogo
with tab2:
    st.header("Pronóstico Batch")
    st.subheader("LR Model — Inferencia sobre catálogo completo")

    uploaded_file = st.file_uploader("Sube un archivo CSV con el catálogo")
    df_inference_raw = None

    if uploaded_file is not None:
        stringio = StringIO(uploaded_file.getvalue().decode("utf-8"))
        stringio.read()
        df_inference_raw = pd.read_csv(uploaded_file)

        st.write("Vista previa del archivo subido:")
        gt_batch_raw = (
            GT(df_inference_raw.head())
            .tab_header(title="Batch Inference Data", subtitle="February 2025")
            .fmt_currency(columns=["price"])
        )
        st.html(gt_batch_raw)

    if st.button("Predecir"):
        if df_inference_raw is None:
            st.warning("Por favor sube un archivo CSV antes de predecir.")
        else:
            df_inference_raw.columns = [col.lower() for col in df_inference_raw.columns]

            df_batch = df_inference_raw.filter(
                [
                    "neighborhood",
                    "lotarea",
                    "bedroomabvgr",
                    "fullbath",
                    "halfbath",
                    "garagecars",
                ]
            ).dropna()

            with open("artifacts/m1_lr/model.pkl", "rb") as f:
                m1_lr = pickle.load(f)
            with open("artifacts/m1_lr/ohe.pkl", "rb") as f:
                m1_lr_ohe = pickle.load(f)

            m1_lr_ohe_cols = m1_lr_ohe.get_feature_names_out()
            X_inference = pd.concat(
                [
                    df_batch.select_dtypes("number").reset_index(drop=True),
                    pd.DataFrame(
                        m1_lr_ohe.transform(df_batch[["neighborhood"]]),
                        columns=m1_lr_ohe_cols,
                    ),
                ],
                axis=1,
            )

            m1_lr_batch_preds = m1_lr.predict(X_inference)
            df_batch_union = pd.concat(
                [
                    df_inference_raw[["id"]],
                    df_batch.assign(price=m1_lr_batch_preds),
                ],
                axis=1,
            )

            csv = df_batch_union.to_csv().encode("utf-8")
            st.download_button(
                "Descargar predicciones",
                data=csv,
                file_name="predictions.csv",
                mime="text/csv",
            )

            gt_batch_union = (
                GT(df_batch_union)
                .tab_header(title="Predicciones batch", subtitle="February 2025")
                .fmt_currency(columns=["price"])
            )
            st.html(gt_batch_union)
    else:
        st.info("Sube un CSV y presiona 'Predecir' para generar el archivo de pronósticos.")

# ── Tab 3: Feedback negocio ───────────────────────────────────────────────────
# Líder de planeación: capturar observaciones en texto por producto/grupo
with tab3:
    st.header("Feedback negocio")
    st.info("Captura observaciones sobre productos o grupos que no están funcionando bien.")

    # TODO: conectar a base de datos (RDS / DynamoDB) para persistir feedback
    with st.form("feedback_form"):
        producto = st.text_input("Producto o grupo de producto")
        neighborhood_fb = st.selectbox(
            "Vecindario / Segmento",
            options=NEIGHBORHOODS,
            key="neighborhood_feedback",
        )
        observacion = st.text_area("Observación")
        submitted = st.form_submit_button("Guardar feedback")
        if submitted:
            if not producto or not observacion:
                st.warning("Por favor completa todos los campos.")
            else:
                st.success(f"Feedback guardado para '{producto}'. (Pendiente: persistir en BD)")

# ── Tab 4: Productos Problema ─────────────────────────────────────────────────
# Líder de planeación / equipo ML: listado de productos marcados con problemas
with tab4:
    st.header("Productos Problema")
    st.info("Lista de productos identificados con problemas por el equipo de negocio.")

    # TODO: leer desde base de datos donde se guarda el feedback del tab3
    st.warning("Pendiente: conectar a la base de datos de feedback para listar productos problema.")

# ── Tab 5: Evaluación de modelos ──────────────────────────────────────────────
# Chief Applied Scientist: KPIs de error, groundtruth vs predicciones
with tab5:
    st.header("Evaluación de modelos")
    st.info("KPIs de error por grupo de producto y a nivel producto.")

    # TODO: leer métricas de evaluación desde parquet o base de datos
    st.warning("Pendiente: cargar métricas de evaluación (MAE, RMSE, MAPE) y groundtruth vs predicciones.")
