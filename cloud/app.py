"""Public EconCalGPT demo. No credentials or live operations are required."""
import sys
from decimal import Decimal
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from mmis import __version__  # noqa: E402
from mmis.application.impact_engine import MacroRegime  # noqa: E402
from mmis.application.scenario_engine import export_csv, export_json  # noqa: E402
from mmis.presentation.dashboard_data import impact_example, load_dashboard  # noqa: E402
from mmis.presentation.public_demo import PAGES, calendar_rows, market_view, news_rows, scenario  # noqa: E402


def main():
    st.set_page_config(page_title='EconCalGPT | MMIS', layout='wide')
    st.sidebar.title('EconCalGPT')
    st.sidebar.caption(f'MacroMarket Intelligence Suite · {__version__}')
    page = st.sidebar.radio('Navegación', PAGES)
    st.title(page if page != 'Inicio' else 'Inteligencia macroeconómica y financiera')
    st.warning('DEMOSTRACIÓN PÚBLICA · Datos sintéticos históricos. Sin proveedores en vivo, alertas ni órdenes.')
    try:
        data = load_dashboard(ROOT)
        if page == 'Inicio':
            for col, label, count in zip(st.columns(4), ('Indicadores', 'Activos', 'Reglas', 'Proveedores'),
                                         (len(data.catalog.indicators), len(data.catalog.assets), len(data.registry.rules), len(data.catalog.providers)), strict=True):
                col.metric(label, count)
            st.write('Explora el calendario, sorpresas, escenarios, noticias y cotizaciones desde la barra lateral.')
            st.caption('Proyecto de portafolio: Python, Streamlit, análisis económico y ciencia de datos.')
        elif page == 'Calendario':
            st.caption(f'Corte UTC: {data.calendar_cutoff.value.isoformat()}')
            st.dataframe(calendar_rows(ROOT), hide_index=True)
            st.write('Observaciones no conciliadas:', len(data.unresolved))
        elif page == 'Sorpresas':
            st.caption('Escenarios independientes del calendario; evidencia temporal sintética explícita.')
            st.dataframe([{'Indicador': r.code, 'Dirección': r.direction.value, 'Diferencia': str(r.difference.value) if r.difference else 'N/D',
                           'Unidad': r.difference.unit.value if r.difference else 'N/D', 'Z-score': str(r.z_score)} for r in data.surprises], hide_index=True)
        elif page == 'Impacto':
            regime = st.selectbox('Régimen supuesto', list(MacroRegime))
            symbols = tuple(st.multiselect('Activos', data.registry.symbols, default=['DXY', 'QQQ', 'XAUUSD'], max_selections=10))
            if symbols:
                reports = [impact_example(data, r, regime, symbols) for r in data.surprises]
                st.dataframe([{'Indicador': r.surprise.code, **{a.symbol: a.direction.value for a in r.impacts}} for r in reports], hide_index=True)
                for report in reports:
                    with st.expander(report.surprise.code):
                        for a in report.impacts:
                            st.write(a.symbol, a.explanation_es)
            st.caption('Hipótesis condicionales, no recomendaciones de inversión.')
        elif page == 'Escenarios':
            forecast = Decimal(str(st.number_input('Consenso CPI mensual (%)', -5.0, 10.0, 0.3, step=0.1)))
            shock = Decimal(str(st.number_input('Choque absoluto (pp)', 0.1, 5.0, 0.2, step=0.1)))
            symbols = tuple(st.multiselect('Activos', data.registry.symbols, default=['DXY', 'QQQ', 'XAUUSD'], max_selections=10))
            if symbols:
                report = scenario(ROOT, forecast, shock, symbols)
                st.dataframe([{'Caso': c.name, 'Régimen': c.regime.value, **{a.symbol: a.direction.value for a in c.combined}} for c in report.cases], hide_index=True)
                st.download_button('Exportar JSON', export_json(report), 'scenario.json', 'application/json')
                st.download_button('Exportar CSV', export_csv(report), 'scenario.csv', 'text/csv')
            st.caption('Tres choques conjuntos por régimen; no son probabilidades.')
        elif page == 'Noticias':
            minimum = st.slider('Relevancia mínima', 0, 100, 70)
            undated = st.checkbox('Incluir noticias sin fecha')
            st.dataframe(news_rows(ROOT, minimum, undated), hide_index=True)
            st.caption('Titulares artificiales; relevancia heurística.')
        elif page == 'Mercado':
            age = st.slider('Antigüedad máxima (segundos)', 1, 3600, 60)
            rows, fresh, result = market_view(ROOT, age)
            st.metric('Cotizaciones recientes en el corte sintético', len(fresh))
            st.dataframe([{'Activo': r.mapping.symbol, 'Precio': str(r.quote.price), 'UTC': r.quote.quoted_at.value.isoformat(), 'Tipo': r.mapping.kind, 'Reciente': r in fresh} for r in rows], hide_index=True)
            st.write('Reacción EURUSD a cinco minutos:', str(result.percent), '%')
            st.caption('No demuestra causalidad.')
        else:
            st.caption('Verificación posterior independiente y benchmark artificial; no conectividad real.')
            st.dataframe([{'Indicador': v.code, 'Estado': v.status} for v in data.verification], hide_index=True)
            st.dataframe([{'Proveedor': m.provider, 'P95 (ms)': str(m.detection.p95), 'Puntuación': str(score)} for m, score in data.ranking], hide_index=True)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        st.error('No se pudieron cargar los datos de demostración. Revisa el paquete publicado.')


if __name__ == '__main__':
    main()
