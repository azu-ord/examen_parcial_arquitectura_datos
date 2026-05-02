"""Front css"""

import streamlit as st

def define_styles_app() -> None:
    """Define styles for the app."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

        :root {
            --itam-green: #007A5E;
            --itam-green-dark: #00664F;
            --itam-teal: #1B8797;
            --itam-pink: #E75A8A;
            --background-color: #FFFFFF;
            --soft-background: #F7F9FA;
            --card-background: #FFFFFF;
            --text-color: #2F3A4A;
            --muted-text: #6B778C;
            --border-color: #D9DEE7;
        }

        html, body, [class*="css"] {
            font-family: 'Inter', sans-serif;
            font-size: 16px;
            color: var(--text-color);
            background-color: var(--background-color);
        }

        .stApp {
            background-color: var(--background-color);
            color: var(--text-color);
        }

        .block-container {
            padding-top: 0rem !important;
            padding-bottom: 2rem;
            max-width: 100%;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }

        /* Elimina el padding interno que Streamlit añade sobre el primer elemento */
        div[data-testid="stAppViewBlockContainer"] {
            padding-top: 0rem !important;
        }

        div[data-testid="stMainBlockContainer"] {
            padding-top: 0rem !important;
        }

        div[data-testid="stVerticalBlock"] > div:first-child {
            margin-top: 0rem !important;
        }


        h1 {
            color: var(--text-color);
            font-weight: 800;
            letter-spacing: -0.04em;
            font-size: 2.7rem;
            margin-bottom: 0.4rem;
        }

        h2 {
            color: var(--text-color);
            font-weight: 750;
            letter-spacing: -0.03em;
            font-size: 1.8rem;
            margin-top: 1.5rem;
        }

        h3 {
            color: var(--text-color);
            font-weight: 700;
            letter-spacing: -0.02em;
        }

        p, label, span, div {
            color: var(--text-color);
        }

        .app-topbar {
            background-color: var(--itam-green);
            color: #FFFFFF;
            padding: 0.85rem 1.25rem;
            border-radius: 0;
            margin-bottom: 0rem;
            margin-left: -1rem;
            margin-right: -1rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }

        .app-topbar-logo {
            color: #FFFFFF;
            font-weight: 800;
            font-size: 1.55rem;
            letter-spacing: -0.05em;
            line-height: 1.1;
        }

        .app-topbar-platform {
            color: rgba(255, 255, 255, 0.85);
            font-size: 1rem;
            font-weight: 500;
            margin-top: 0.1rem;
            letter-spacing: 0;
        }

        .app-topbar-title {
            color: #FFFFFF;
            font-size: 0.95rem;
            font-weight: 600;
            opacity: 0.95;
        }

        .app-title-block {
            padding-bottom: 1.25rem;
            margin-bottom: 1.5rem;
            border-bottom: 1px solid var(--border-color);
        }

        .app-title-block h1 {
            margin-bottom: 0.35rem;
        }

        .app-subtitle {
            color: var(--muted-text);
            font-size: 1rem;
            line-height: 1.5;
        }

        .section-card {
            background-color: var(--card-background);
            border: 1px solid var(--border-color);
            border-top: 3px solid var(--itam-green);
            border-radius: 4px;
            padding: 1.25rem;
            margin-bottom: 1.25rem;
            box-shadow: 0 2px 8px rgba(0,0,0,0.07);
        }

        /* Botones */
        .stButton > button {
            background-color: var(--itam-green);
            color: #FFFFFF;
            border-radius: 4px;
            border: none;
            padding: 0.6rem 1rem;
            font-weight: 700;
            letter-spacing: 0.01em;
            transition: all 0.2s ease;
        }

        .stButton > button:hover {
            background-color: var(--itam-green-dark);
            color: #FFFFFF;
            border: none;
        }

        .stButton > button:focus {
            box-shadow: 0 0 0 3px rgba(0, 122, 94, 0.2);
            color: #FFFFFF;
        }

        /* Tabs estilo Canvas/ITAM */
        div[data-baseweb="tab-list"] {
            gap: 0.25rem;
            border-bottom: 1px solid var(--border-color);
            margin-bottom: 1.5rem;
        }

        button[data-baseweb="tab"] {
            color: var(--text-color);
            font-size: 0.95rem;
            font-weight: 600;
            padding: 0.75rem 1rem;
            border-bottom: 3px solid transparent;
        }

        button[data-baseweb="tab"]:hover {
            color: var(--itam-green);
            background-color: var(--soft-background);
        }

        button[data-baseweb="tab"][aria-selected="true"] {
            color: var(--itam-green);
            border-bottom: 3px solid var(--itam-green);
        }

        /* Inputs */
        div[data-baseweb="select"] > div {
            background-color: var(--card-background);
            border-radius: 4px;
            border: 1px solid var(--border-color);
            box-shadow: none;
            min-height: 44px;
        }

        div[data-baseweb="select"] > div:hover {
            border-color: var(--itam-green);
        }

        div[data-baseweb="select"] > div:focus-within {
            border-color: var(--itam-green);
            box-shadow: 0 0 0 1px var(--itam-green);
        }

        input {
            color: var(--text-color);
        }

        /* Number input */
        div[data-testid="stNumberInput"] input {
            border-radius: 4px;
        }

        /* Metrics */
        div[data-testid="stMetric"] {
            background-color: var(--card-background);
            border: 1px solid var(--border-color);
            border-top: 3px solid var(--itam-green);
            border-radius: 4px;
            padding: 1rem;
            box-shadow: 0 2px 8px rgba(0,0,0,0.07);
            transition: box-shadow 0.2s ease;
        }

        div[data-testid="stMetric"]:hover {
            box-shadow: 0 4px 16px rgba(0,0,0,0.11);
        }

        div[data-testid="stMetricLabel"] {
            color: var(--muted-text);
            font-weight: 600;
        }

        div[data-testid="stMetricValue"] {
            color: var(--itam-green);
            font-weight: 800;
        }

        /* File uploader */
        div[data-testid="stFileUploader"] section {
            border: 1px dashed var(--itam-green);
            border-radius: 4px;
            background-color: var(--soft-background);
        }

        /* Dataframes */
        div[data-testid="stDataFrame"] {
            border: 1px solid var(--border-color);
            border-radius: 4px;
            overflow: hidden;
        }

        /* Expanders */
        div[data-testid="stExpander"] {
            background-color: var(--card-background);
            border-radius: 4px;
            border: 1px solid var(--border-color);
        }

        /* Sliders */
        div[data-testid="stSlider"] {
            padding-top: 0.25rem;
            padding-bottom: 0.75rem;
        }

        /* Mensajes */
        div[data-testid="stAlert"] {
            border-radius: 4px;
            border-left: 4px solid var(--itam-green);
        }

        #MainMenu {
            display: none;
        }

        footer {
            display: none;
        }

        header[data-testid="stHeader"] {
            display: none;
        }

        /* ── Forecast cards ─────────────────────────────────────── */
        .forecast-card {
            border: 1px solid var(--border-color);
            border-radius: 6px;
            padding: 1.5rem;
            text-align: center;
            height: 100%;
            box-shadow: 0 2px 8px rgba(0,0,0,0.07);
            transition: box-shadow 0.2s ease;
        }

        .forecast-card:hover {
            box-shadow: 0 4px 16px rgba(0,0,0,0.11);
        }

        .forecast-card-label {
            color: var(--muted-text);
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.09em;
            text-transform: uppercase;
            margin-bottom: 0.75rem;
        }

        .forecast-card-value {
            color: var(--itam-green);
            font-size: 3.8rem;
            font-weight: 800;
            line-height: 1;
            letter-spacing: -0.04em;
        }

        .forecast-card-unit {
            color: var(--muted-text);
            font-size: 0.85rem;
            margin-top: 0.3rem;
            margin-bottom: 1.25rem;
        }

        .forecast-card-ic {
            display: flex;
            justify-content: center;
            gap: 2.5rem;
            border-top: 1px solid var(--border-color);
            padding-top: 0.9rem;
        }

        .ic-label {
            color: var(--muted-text);
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            display: block;
            margin-bottom: 0.15rem;
        }

        .ic-value {
            color: var(--text-color);
            font-size: 1.2rem;
            font-weight: 700;
        }

        .detail-card {
            border: 1px solid var(--border-color);
            border-radius: 6px;
            padding: 1.5rem;
            height: 100%;
            box-shadow: 0 2px 8px rgba(0,0,0,0.07);
            transition: box-shadow 0.2s ease;
        }

        .detail-card:hover {
            box-shadow: 0 4px 16px rgba(0,0,0,0.11);
        }

        .detail-card-label {
            color: var(--muted-text);
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.09em;
            text-transform: uppercase;
            margin-bottom: 1rem;
        }

        .detail-row {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            padding: 0.35rem 0;
            border-bottom: 1px solid var(--border-color);
            font-size: 0.85rem;
            gap: 1rem;
        }

        .detail-row:last-child {
            border-bottom: none;
        }

        .detail-key {
            color: var(--muted-text);
            white-space: nowrap;
        }

        .detail-val {
            color: var(--text-color);
            font-weight: 600;
            text-align: right;
        }

        /* ── Sidebar ────────────────────────────────────────────── */
        section[data-testid="stSidebar"] {
            background-color: #FFFFFF;
            border-right: 1px solid var(--border-color);
        }

        section[data-testid="stSidebar"] > div {
            padding: 0.75rem 0.75rem 1rem;
        }

        .sidebar-brand {
            font-size: 1rem;
            font-weight: 800;
            color: var(--text-color);
            letter-spacing: -0.02em;
            margin-top: 0.25rem;
        }

        .sidebar-brand-sub {
            font-size: 0.71rem;
            color: var(--muted-text);
            margin-top: 0.15rem;
            line-height: 1.4;
        }

        hr.sidebar-divider {
            border: none;
            border-top: 1px solid var(--border-color);
            margin: 0.75rem 0;
        }

        .nav-section-label {
            color: var(--muted-text);
            font-size: 0.65rem;
            font-weight: 700;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            margin: 0.6rem 0 0.15rem;
            padding: 0 0.5rem;
        }

        .sidebar-footer {
            font-size: 0.71rem;
            color: var(--muted-text);
            line-height: 1.7;
        }

        /* Botones de nav en sidebar — inactivo */
        section[data-testid="stSidebar"] button[kind="secondary"],
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
            color: var(--text-color) !important;
            text-align: left !important;
            justify-content: flex-start !important;
            padding: 0.42rem 0.75rem !important;
            font-weight: 500 !important;
            font-size: 0.88rem !important;
        }

        section[data-testid="stSidebar"] button[kind="secondary"]:hover,
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"]:hover {
            background: var(--soft-background) !important;
            color: var(--itam-green) !important;
        }

        /* Botones de nav en sidebar — activo */
        section[data-testid="stSidebar"] button[kind="primary"],
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
            background: rgba(0, 122, 94, 0.1) !important;
            border: none !important;
            box-shadow: none !important;
            color: var(--itam-green) !important;
            text-align: left !important;
            justify-content: flex-start !important;
            padding: 0.42rem 0.75rem !important;
            font-weight: 600 !important;
            font-size: 0.88rem !important;
        }

        section[data-testid="stSidebar"] button[kind="primary"]:hover,
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"]:hover {
            background: rgba(0, 122, 94, 0.18) !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_itam_header() -> None:
    """Render ITAM-style header."""
    st.markdown(
        """
        <div class="app-topbar">
            <div>
                <div class="app-topbar-logo">ITAM</div>
                <div class="app-topbar-platform">Plataforma de Pronóstico de Ventas · 1C Company</div>
            </div>
            <div class="app-topbar-title">Arquitectura de Datos · Métodos de Gran Escala</div>
        </div>
        """,
        unsafe_allow_html=True,
    )