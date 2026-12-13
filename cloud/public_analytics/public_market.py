"""Market monitor using synthetic quotes only."""

import json
from datetime import datetime
from pathlib import Path

import streamlit as st

from mmis.application.market_engine import reaction, snapshot
from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.catalogs.loader import load_catalog
from mmis.infrastructure.providers.market import load_mappings, normalize_quote


def render_market(root: Path) -> None:
    st.title("Cotizaciones financieras")
    st.warning("Datos sinteticos. No son precios actuales ni senales de trading.")
    catalog = load_catalog(root / "config/catalogs")
    mappings = load_mappings(root / "config/market/fixture_mapping.json", catalog, "fixture")
    raw = json.loads((root / "data/fixtures/market/quotes.json").read_text(encoding="utf-8"))
    rows = tuple(
        normalize_quote(
            json.dumps(r).encode(),
            next(m for m in mappings if m.external == r["symbol"]),
            DateTimeUTC(datetime.fromisoformat(r["observed"])),
        )
        for r in raw
    )
    cutoff = DateTimeUTC(datetime.fromisoformat("2026-01-09T13:35:01Z"))
    max_age = st.sidebar.slider("Antiguedad maxima (segundos)", 1, 3600, 60)
    selected = st.sidebar.multiselect(
        "Activos", sorted({m.symbol for m in mappings}), default=["EURUSD", "AAPL"]
    )
    latest = snapshot(rows, cutoff, max_age=max_age)
    st.metric(
        "Cotizaciones recientes seleccionadas", sum(r.mapping.symbol in selected for r in latest)
    )
    st.dataframe(
        [
            {
                "Activo": r.mapping.symbol,
                "Precio": str(r.quote.price),
                "Tipo": r.mapping.kind,
                "Proveedor": r.mapping.provider,
                "Timestamp UTC": r.quote.quoted_at.value.isoformat(),
                "Reciente": r in latest,
            }
            for r in rows
            if r.mapping.symbol in selected
        ]
    )
    st.subheader("Reaccion observada en EURUSD (simulacion)")
    result = reaction(
        tuple(r for r in rows if r.mapping.symbol == "EURUSD"),
        DateTimeUTC(datetime.fromisoformat("2026-01-09T13:30:00Z")),
        cutoff,
    )
    st.write("Variacion porcentual:", str(result.percent), "%")
    st.caption("No implica causalidad. Los cierres diarios no se utilizan en esta medicion.")
