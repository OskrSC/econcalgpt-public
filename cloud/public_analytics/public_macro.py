"""EconCalGPT dashboard, offline demonstration only."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from mmis.application.impact_engine import MacroRegime
from mmis.presentation.dashboard_data import (
    field_text,
    filter_events,
    impact_example,
    load_dashboard,
)


def render_macro(root: Path, page: str) -> None:
    data = load_dashboard(root)
    zone = st.sidebar.selectbox(
        "Zona horaria", ["America/Mexico_City", "UTC", "America/New_York"], key="public-macro-zone"
    )
    indicators = {i.code.value: i for i in data.catalog.indicators}

    def number(value: Decimal | None) -> str:
        if value is None:
            return "N/D"
        return format(value, ".4f").rstrip("0").rstrip(".") or "0"

    def percent(value: Decimal | None) -> str:
        return "N/D" if value is None else f"{value * 100:.1f}%"

    if page == "Inicio":
        st.title("Inteligencia macroeconómica")
        st.caption("Vista ejecutiva · Fase 12 · Conjuntos sintéticos independientes")
        columns = st.columns(5)
        columns[0].metric("Indicadores", len(data.catalog.indicators))
        columns[1].metric("Activos", len(data.catalog.assets))
        columns[2].metric("Reglas de impacto", len(data.registry.rules))
        columns[3].metric("Proveedores", len(data.catalog.providers))
        columns[4].metric("Eventos consolidados", len(data.events))
        st.subheader("Calidad del calendario")
        st.dataframe([data.counts], hide_index=True, width="stretch")
        st.info(
            "Selecciona un módulo en la barra lateral. Las sorpresas e impactos son escenarios independientes del calendario."
        )
    elif page == "Calendario":
        st.title("Calendario económico")
        st.caption(f"Corte del fixture: {data.calendar_cutoff.value.isoformat()}")
        dates = [e.scheduled.value.astimezone(ZoneInfo(zone)).date() for e in data.events]
        cols = st.columns(2)
        start = cols[0].date_input("Desde", min(dates, default=date(2026, 1, 9)))
        end = cols[1].date_input("Hasta", max(dates, default=date(2026, 1, 10)))
        countries = st.multiselect("País", data.catalog.countries)
        currencies = st.multiselect("Moneda", data.catalog.currencies)
        importance = st.multiselect("Importancia", ["low", "medium", "high", "critical"])
        query = st.text_input("Buscar indicador")
        if start > end:
            st.error("La fecha inicial debe preceder a la final.")
        else:
            events = filter_events(
                data,
                zone,
                start,
                end,
                tuple(countries),
                tuple(currencies),
                tuple(importance),
                query,
            )
            if not events:
                st.info("Sin eventos para los filtros seleccionados.")
            else:
                st.dataframe(
                    [
                        {
                            "Indicador": indicators[e.code].name_es,
                            "Código": e.code,
                            "Fecha local": e.scheduled.value.astimezone(ZoneInfo(zone)).isoformat(),
                            "Período": e.period,
                            "Moneda": indicators[e.code].currency.value,
                            "Unidad": indicators[e.code].unit.value,
                            "Previo": field_text(e.previous),
                            "Consenso": field_text(e.forecast),
                            "Actual": field_text(e.actual),
                        }
                        for e in events
                    ],
                    hide_index=True,
                    width="stretch",
                )
                for e in events:
                    with st.expander(f"Procedencia · {e.code} · {e.period}"):
                        for label, field in [
                            ("Previo", e.previous),
                            ("Consenso", e.forecast),
                            ("Actual", e.actual),
                        ]:
                            st.write(label, field_text(field))
                            st.dataframe(
                                [
                                    {
                                        "Proveedor": c.provider,
                                        "ID": c.external_id,
                                        "Observado UTC": c.observed.value.isoformat(),
                                        "Valor": str(c.value.value),
                                    }
                                    for c in field.candidates
                                ],
                                hide_index=True,
                            )
        st.subheader("Observaciones no reconciliadas")
        st.dataframe(
            [
                {
                    "Proveedor": r.provider,
                    "Código": r.code,
                    "Período": r.period or "N/D",
                    "ID": r.external_id,
                }
                for r in data.unresolved
            ],
            hide_index=True,
        )
    elif page == "Sorpresas":
        st.title("Sorpresas económicas")
        st.caption(
            "Escenarios independientes con timestamps sintéticos explícitos; no son los snapshots del calendario."
        )
        st.dataframe(
            [
                {
                    "Indicador": r.code,
                    "Dirección": r.direction.value,
                    "Diferencia": number(r.difference.value if r.difference else None),
                    "Unidad": r.difference.unit.value if r.difference else "N/D",
                    "Relativa (%)": number(r.relative_percent),
                    "Z-score": number(r.z_score),
                    "Z robusto": number(r.robust_z),
                    "Historial": len(r.history_ids),
                    "Magnitud": r.magnitude,
                }
                for r in data.surprises
            ],
            hide_index=True,
        )
        code = st.selectbox("Detalle de escenario", [r.code for r in data.surprises])
        report = next(r for r in data.surprises if r.code == code)
        st.write("Corte UTC:", report.cutoff.value.isoformat())
        st.write(
            "Publicación:",
            report.release.id,
            "Consenso:",
            report.forecast.id if report.forecast else "N/D",
        )
        st.write("Historial elegible:", list(report.history_ids))
    elif page == "Impacto":
        st.title("Impacto financiero")
        st.caption("Hipótesis condicionadas, no pronósticos ni recomendaciones de inversión.")
        regime = st.selectbox(
            "Régimen supuesto",
            list(MacroRegime),
            format_func=lambda r: {
                "unknown": "Desconocido",
                "inflation_dominant": "Inflación dominante",
                "growth_dominant": "Crecimiento dominante",
            }[r.value],
        )
        symbols = st.multiselect(
            "Activos", data.registry.symbols, default=["DXY", "SPY", "QQQ", "XAUUSD", "WTI"]
        )
        if not symbols:
            st.info("Selecciona al menos un activo.")
        else:
            reports = [impact_example(data, r, regime, tuple(symbols)) for r in data.surprises]
            matrix = [
                {"Indicador": r.surprise.code, **{a.symbol: a.direction.value for a in r.impacts}}
                for r in reports
            ]
            frame = pd.DataFrame(matrix)
            palette = {
                "bullish": "#166534",
                "bearish": "#991b1b",
                "neutral": "#334155",
                "contextual": "#854d0e",
                "unknown": "#475569",
            }

            def style_direction(value: str) -> str:
                color = palette.get(value)
                return f"background-color: {color}; color: white" if color else ""

            st.dataframe(
                frame.style.apply(lambda column: column.map(style_direction), subset=list(symbols)),
                hide_index=True,
                width="stretch",
            )
            for report in reports:
                with st.expander(report.surprise.code):
                    for asset in report.impacts:
                        st.write(
                            f"{asset.symbol} · {asset.direction.value}: {asset.explanation_es}"
                        )
            st.caption(f"Reglas {data.registry.version} · SHA-256 {data.registry.digest}")
    elif page == "Fuentes oficiales":
        st.title("Contraste de fuentes oficiales")
        st.caption(
            f"Corte independiente: {data.official_cutoff.value.isoformat()} · Coincidencia de snapshots, no certificación de publicación original."
        )
        for v in data.verification:
            st.subheader(f"{v.code} · {v.status}")
            st.dataframe(
                [
                    {
                        "Proveedor": e.spec.provider,
                        "Serie": e.spec.series,
                        "Período": e.period,
                        "Valor": str(e.value.value),
                        "Unidad": e.value.unit.value,
                        "Observado UTC": e.observed.value.isoformat(),
                    }
                    for e in v.evidence
                ],
                hide_index=True,
            )
    elif page == "Proveedores":
        st.title("Calidad de proveedores")
        st.caption("Benchmark artificial · No representa latencias reales.")
        st.dataframe(
            [
                {
                    "Proveedor": m.provider,
                    "Muestras": m.opportunities,
                    "P50 (ms)": number(m.detection.p50),
                    "P95 (ms)": number(m.detection.p95),
                    "P99 (ms)": number(m.detection.p99),
                    "Disponibilidad": percent(m.availability),
                    "Completitud": percent(m.completeness),
                    "Coincidencia": percent(m.snapshot_match_rate),
                    "Puntuación": number(score),
                }
                for m, score in data.ranking
            ],
            hide_index=True,
        )
        chart = pd.DataFrame(
            [
                {"Proveedor": m.provider, "P95 (ms)": float(m.detection.p95)}
                for m, _ in data.ranking
                if m.detection.p95 is not None
            ]
        )
        if not chart.empty:
            st.bar_chart(chart.set_index("Proveedor"))
        st.caption(
            "Política sintética: 40% latencia, 20% disponibilidad, 20% completitud, 20% coincidencia."
        )
