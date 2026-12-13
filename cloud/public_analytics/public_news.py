"""EconCalGPT news dashboard: local fixtures only."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st

from mmis.domain.enums import NewsCategory
from mmis.infrastructure.providers.news import PROVIDERS
from mmis.presentation.news_dashboard_data import (
    NewsFilters,
    category_counts,
    csv_selection,
    export_selection,
    filter_news,
    load_news_dashboard,
    timeline,
)


def render_news(root: Path) -> None:
    st.title("Inteligencia de noticias financieras")
    st.warning("DEMO · Titulares sintéticos. Sin consultas externas, persistencia ni alertas.")
    try:
        report = load_news_dashboard(root)
    except (OSError, ValueError, KeyError, TypeError):
        st.error("Fixtures o catálogos inválidos. Revisa la instalación.")
        st.stop()
    st.caption(f"Corte UTC: {report.cutoff.value.isoformat()} · Reglas {report.rule_version}")
    labels = {
        "monetary": "Monetaria",
        "macro": "Macroeconomía",
        "energy": "Energía",
        "corporate": "Corporativa",
        "geopolitical": "Geopolítica",
        "other": "Otras",
    }
    page = st.sidebar.radio("Vista", ["Resumen", "Noticias", "Grupos", "Descubrimiento"])
    category = st.sidebar.multiselect(
        "Categorías", list(NewsCategory), format_func=lambda x: labels[x.value]
    )
    providers = st.sidebar.multiselect("Proveedores", PROVIDERS)
    assets = sorted(
        {s for c in report.clusters for a in c.members for s in a.direct_assets + a.related_assets}
    )
    symbols = st.sidebar.multiselect("Activos", assets)
    minimum = st.sidebar.slider("Relevancia mínima", 0, 100, 0)
    query = st.sidebar.text_input("Buscar titular o fuente")
    direct = st.sidebar.checkbox("Solo asociaciones directas")
    undated = st.sidebar.checkbox("Incluir sin fecha", value=False)
    zone = st.sidebar.selectbox("Zona horaria", ["America/Mexico_City", "America/New_York", "UTC"])
    filters = NewsFilters(
        tuple(category),
        tuple(providers),
        tuple(symbols),
        Decimal(minimum),
        query,
        undated or page == "Descubrimiento",
        direct,
    )
    views = filter_news(report, filters)
    if page == "Descubrimiento":
        # Same filters, then only undated members; no exports in this view.
        views = tuple(
            replace(v, matches=tuple(a for a in v.matches if a.observation.published is None))
            for v in views
            if any(a.observation.published is None for a in v.matches)
        )
    matched = [a for v in views for a in v.matches]
    cols = st.columns(4)
    cols[0].metric("Observaciones", sum(len(c.members) for c in report.clusters))
    cols[1].metric("Coincidencias", len(matched))
    cols[2].metric("Grupos filtrados", len(views))
    cols[3].metric("Sin fecha (total)", report.undated)
    if not matched:
        st.info("No hay noticias para los filtros seleccionados.")
    if page == "Resumen" and matched:
        st.subheader("Distribución temática de coincidencias")
        counts = category_counts(views)
        st.bar_chart(
            pd.DataFrame(
                {"Categoría": [labels[k] for k in counts], "Noticias": list(counts.values())}
            ).set_index("Categoría")
        )
        st.subheader("Cronología por fecha de publicación")
        dates = timeline(views, zone)
        if dates:
            st.bar_chart(
                pd.DataFrame({"Fecha": list(dates), "Noticias": list(dates.values())}).set_index(
                    "Fecha"
                )
            )
        else:
            st.info("Sin publicaciones fechadas para la cronología.")
    else:
        st.subheader("Grupos de noticias" if page == "Grupos" else "Noticias seleccionadas")
        for view in views:
            st.caption(
                f"Grupo {view.cluster.id[:12]} · {len(view.matches)} coincidencias de {len(view.cluster.members)} miembros"
            )
            for a in view.matches:
                item = a.observation
                st.text(item.title)
                st.write(
                    f"{labels[a.category.value]} · {item.provider} · Relevancia {a.relevance}/100"
                )
                st.write("Directos:", ", ".join(a.direct_assets) or "N/D")
                st.write("Relacionados:", ", ".join(a.related_assets) or "N/D")
                st.write(a.explanation_es)
                with st.expander("Procedencia y relevancia"):
                    st.text(item.source)
                    st.text(item.url)
                    st.write(
                        "Publicación UTC:",
                        item.published.value.isoformat() if item.published else "Desconocida",
                    )
                    st.write(
                        "Indexación UTC:", item.indexed.value.isoformat() if item.indexed else "N/D"
                    )
                    st.write("Observación UTC:", item.observed.value.isoformat())
                    st.write("Términos:", list(a.matched_terms))
                    st.table(
                        pd.DataFrame(
                            {
                                "Dimensión": ["Temática", "Entidades", "Fuente", "Actualidad"],
                                "Valor": [str(x) for x in a.dimensions],
                                "Peso": [str(x) for x in report.policy.weights],
                            }
                        )
                    )
            if page == "Grupos":
                with st.expander("Todos los miembros originales (incluidos los no coincidentes)"):
                    for a in view.cluster.members:
                        st.text(f"{a.observation.provider}: {a.observation.title}")
                        st.text(a.observation.url)
    if page != "Descubrimiento":
        st.caption("CSV: solo coincidencias. JSON: coincidencias y grupos originales completos.")
        st.download_button(
            "Exportar JSON",
            export_selection(report, filters),
            "news_selection.json",
            "application/json",
        )
        st.download_button(
            "Exportar CSV", csv_selection(report, filters), "news_selection.csv", "text/csv"
        )
    else:
        st.caption(
            "Descubrimiento: fecha de indexación no equivale a publicación. Exportación disponible desde Noticias incluyendo registros sin fecha."
        )
