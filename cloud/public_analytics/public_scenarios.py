"""Standalone Streamlit laboratory; does not modify dashboard.py."""

from decimal import Decimal, InvalidOperation
from pathlib import Path

import streamlit as st

from mmis.application.impact_engine import MacroRegime, load_rules
from mmis.application.scenario_engine import ScenarioDefinition, export_csv, export_json, simulate
from mmis.infrastructure.catalogs.loader import load_catalog


def render_scenarios(root: Path) -> None:
    st.title("Laboratorio de escenarios económicos")
    st.warning("HIPOTÉTICO — sin publicaciones reales, probabilidades ni órdenes de trading.")
    catalog = load_catalog(root / "config/catalogs")
    registry = load_rules(root / "config/impact/rules.json", catalog)
    codes = sorted({rule.code for rule in registry.rules})
    labels = {i.code.value: f"{i.name_es} ({i.unit.value})" for i in catalog.indicators}
    defaults = {
        "US_CPI_MOM": ("0.3", "0.2"),
        "US_NFP": ("175000", "50000"),
        "US_CRUDE_STOCK": ("-800000", "1700000"),
        "US_UNEMPLOYMENT": ("4.2", "0.1"),
    }
    chosen = st.multiselect(
        "Indicadores simultáneos (máximo 5)",
        codes,
        default=["US_CPI_MOM"],
        max_selections=5,
        format_func=lambda c: labels[c],
    )
    symbols = st.multiselect(
        "Activos", registry.symbols, default=["DXY", "SPY", "QQQ", "XAUUSD", "WTI"]
    )
    regimes = st.multiselect(
        "Regímenes",
        [r.value for r in MacroRegime],
        default=[MacroRegime.INFLATION.value, MacroRegime.GROWTH.value],
    )
    if not 1 <= len(chosen) <= 5:
        st.info("Seleccione entre uno y cinco indicadores.")
        return
    definitions = []
    try:
        for code in chosen:
            st.subheader(labels[code])
            default_forecast, default_shock = defaults.get(code, ("0", "0.1"))
            a, b = st.columns(2)
            forecast = a.text_input("Consenso supuesto", default_forecast, key=f"f-{code}")
            shock = b.text_input("Magnitud absoluta positiva", default_shock, key=f"s-{code}")
            definitions.append(ScenarioDefinition(code, Decimal(forecast), Decimal(shock)))
        report = simulate(
            tuple(definitions),
            tuple(symbols),
            tuple(MacroRegime(r) for r in regimes),
            catalog,
            registry,
        )
    except (ValueError, InvalidOperation) as exc:
        st.error(str(exc))
        return
    st.caption(
        "Tres choques conjuntos: todos por debajo, todos en línea, todos por encima. No son probabilidades."
    )
    rows = []
    for case in report.cases:
        rows.append(
            {
                "Escenario": case.name,
                "Régimen": case.regime.value,
                **{a.symbol: a.direction.value for a in case.combined},
            }
        )
    st.dataframe(rows, hide_index=True)
    for case in report.cases:
        with st.expander(f"{case.name} / {case.regime.value}"):
            for result in case.reports:
                surprise = result.surprise
                st.write(surprise.code, "Sorpresa:", str(surprise.difference))
                for asset in result.impacts:
                    st.write(f"{asset.symbol}: {asset.direction.value}. {asset.explanation_es}")
    st.caption(f"Reglas {report.rule_version} · SHA-256 {report.rule_digest}")
    st.download_button("Exportar JSON", export_json(report), "scenario.json", "application/json")
    st.download_button("Exportar CSV", export_csv(report), "scenario.csv", "text/csv")
