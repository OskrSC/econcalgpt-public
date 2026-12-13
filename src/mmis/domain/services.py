"""Minimal domain invariant for surprise; statistical engine is phase 10."""

from mmis.domain.entities import ConsensusForecast, EconomicRelease, EconomicSurprise
from mmis.domain.enums import ForecastKind, SurpriseDirection


def classify_surprise(
    release: EconomicRelease, forecast: ConsensusForecast | None
) -> EconomicSurprise:
    if forecast is not None and forecast.event_id != release.event_id:
        raise ValueError("Forecast belongs to another event")
    # Without verified publication time we cannot establish point-in-time eligibility.
    if (
        forecast is None
        or release.actual is None
        or release.published_at is None
        or forecast.kind != ForecastKind.CONSENSUS
        or forecast.observed_at.value >= release.published_at.value
        or release.revision != 0
    ):
        return EconomicSurprise(release.event_id, release.id, None, None, SurpriseDirection.UNKNOWN)
    diff = release.actual.difference(forecast.value)
    direction = SurpriseDirection.IN_LINE
    if diff.value > 0:
        direction = SurpriseDirection.ABOVE
    elif diff.value < 0:
        direction = SurpriseDirection.BELOW
    return EconomicSurprise(release.event_id, release.id, forecast.id, diff, direction)
