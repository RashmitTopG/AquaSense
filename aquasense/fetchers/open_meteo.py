"""Open-Meteo forecast API (keyless, global). Docs: https://open-meteo.com/en/docs"""
from __future__ import annotations

from ..http import get_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

DAILY_VARS = ["precipitation_sum", "temperature_2m_max", "wind_speed_10m_max", "shortwave_radiation_sum"]
HOURLY_VARS = ["precipitation", "temperature_2m", "wind_speed_10m"]


def fetch_weather(lat: float, lon: float, *, past_days: int = 3, forecast_days: int = 7) -> dict:
    """Recent past + forecast, hourly and daily, in the site's local timezone."""
    return get_json(FORECAST_URL, {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(HOURLY_VARS),
        "daily": ",".join(DAILY_VARS),
        "past_days": past_days,
        "forecast_days": forecast_days,
        "timezone": "auto",
    }, ttl=1800)
