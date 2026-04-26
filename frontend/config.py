"""Front css"""

import streamlit as st

def define_styles_app() -> None:
    """Define styles for the app"""
    st.markdown(
        """
        <style>
        :root {
            --primary-color: #4a90e2;
            --secondary-color: #f0f2f6;
            --electric: #001391;
            --background-color: #ffffff;
            --text-color: #333333;
            --accent-color: #ff6f61;
        }

        html, body, [class*="css"]{
        font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
        font-size: 16px;
        color: var(--text-color);
        background-color: var(--background-color);
        }
        .stApp {
            background-color: var(--secondary-color);
        }
        </style>
        """,
        unsafe_allow_html=True
    )