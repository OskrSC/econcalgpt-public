"""Public module navigation; fixture only, never load operational settings."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "cloud"))

from public_analytics.public_macro import render_macro
from public_analytics.public_market import render_market
from public_analytics.public_news import render_news
from public_analytics.public_operations import render_operations
from public_analytics.public_scenarios import render_scenarios

from mmis import __version__

MODULES = (
    "Inicio",
    "Dashboard macroeconómico",
    "Laboratorio de escenarios",
    "Inteligencia de noticias",
    "Monitor de mercado",
    "Centro de operaciones (demo)",
)
MACRO_VIEWS = ("Inicio", "Calendario", "Sorpresas", "Impacto", "Fuentes oficiales", "Proveedores")


def main() -> None:
    st.set_page_config(page_title="EconCalGPT | MMIS", layout="wide")
    st.sidebar.title("EconCalGPT")
    st.sidebar.caption(f"MacroMarket Intelligence Suite · {__version__} · navegación modular 23.1")
    module = st.sidebar.radio("Módulos", MODULES, key="public-module-navigation")
    st.warning("DEMOSTRACIÓN PÚBLICA · Datos sintéticos. Sin consultas reales, alertas ni órdenes.")
    try:
        if module == "Laboratorio de escenarios":
            render_scenarios(ROOT)
        elif module == "Inteligencia de noticias":
            render_news(ROOT)
        elif module == "Monitor de mercado":
            render_market(ROOT)
        elif module == "Centro de operaciones (demo)":
            render_operations(ROOT)
        elif module == "Dashboard macroeconómico":
            view = st.sidebar.radio("Vista macroeconómica", MACRO_VIEWS, key="public-macro-view")
            render_macro(ROOT, view)
        else:
            render_macro(ROOT, "Inicio")
            st.subheader("Módulos disponibles")
            for name in MODULES[1:]:
                st.write(name)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        st.error("No se pudieron cargar los datos sintéticos. Revisa los archivos del paquete.")


if __name__ == "__main__":
    main()
