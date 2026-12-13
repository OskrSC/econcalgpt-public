"""Synthetic operations showcase. No database, settings, jobs or delivery access."""

import json
from pathlib import Path

import streamlit as st

VIEWS = ("Resumen", "Workers", "Notificaciones", "Bases de datos", "Proveedores", "Configuración")


def demo_report() -> dict[str, object]:
    """Return a fresh illustrative report, not a measurement of any installation."""
    return {
        "mode": "fixture",
        "synthetic": True,
        "cutoff_utc": "2026-01-09T14:00:00Z",
        "databases": [
            {"Base virtual": "Economía", "Estado simulado": "available", "Registros": 223},
            {"Base virtual": "Workers", "Estado simulado": "available", "Registros": 5},
            {"Base virtual": "Notificaciones", "Estado simulado": "available", "Registros": 5},
        ],
        "jobs": [
            {"Worker": name, "Estado simulado": "success", "Bloqueado": False}
            for name in ("calendar", "official", "news", "market", "alerts")
        ],
        "notifications": {"pending": 5, "sent": 0, "deferred": 0, "uncertain": 0},
        "providers": [
            {"Proveedor": name, "Conexión real": False, "Modo": "fixture"}
            for name in ("mt5_calendar", "showmytrades", "bls", "finnhub", "twelve_data")
        ],
        "configuration": {
            "profile": "public_demo",
            "dry_run": True,
            "live_authorized": False,
            "telegram_enabled": False,
            "operational_access": False,
        },
    }


def render_operations(_root: Path) -> None:
    st.title("Centro de operaciones (demostración)")
    st.warning("SIMULACIÓN · Estado ilustrativo, no corresponde a tu instalación local.")
    st.caption("Solo lectura. Sin bases reales, credenciales, ejecución de workers ni envíos.")
    view = st.sidebar.radio("Vista de operaciones", VIEWS, key="public-operations-view")
    report = demo_report()
    if view == "Resumen":
        columns = st.columns(3)
        columns[0].metric("Bases virtuales", 3)
        columns[1].metric("Workers simulados", 5)
        columns[2].metric("Bloqueos simulados", 0)
        st.dataframe(report["databases"], hide_index=True)
    elif view == "Workers":
        st.subheader("Estado de workers simulado")
        st.dataframe(report["jobs"], hide_index=True)
    elif view == "Notificaciones":
        st.subheader("Cola de notificaciones simulada")
        st.json(report["notifications"])
        st.info("La transmisión real está deshabilitada.")
    elif view == "Bases de datos":
        st.subheader("Inventario virtual de bases")
        st.dataframe(report["databases"], hide_index=True)
        st.caption("No se ha inspeccionado ni abierto ninguna base de datos.")
    elif view == "Proveedores":
        st.subheader("Proveedores de ejemplo")
        st.dataframe(report["providers"], hide_index=True)
    else:
        st.subheader("Configuración pública fija")
        st.json(report["configuration"])
    st.download_button(
        "Exportar diagnóstico sintético JSON",
        json.dumps(report, ensure_ascii=False, indent=2),
        "operations-demo.json",
        "application/json",
    )
