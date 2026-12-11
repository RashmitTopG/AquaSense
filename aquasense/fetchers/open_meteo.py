"""Open-Meteo forecast API (keyless, global). Docs: https://open-meteo.com/en/docs"""
from __future__ import annotations

from ..http import get_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

DAILY_VARS = ["precipitation_sum", "temperature_2m_max", "wind_speed_10m_max", "shortwave_radiation_sum"]
HOURLY_VARS = ["precipitation", "temperature_2m", "wind_speed_10m"]


def fetch_weather(lat: float, lon: float, *, past_days: int = 7, forecast_days: int = 7) -> dict:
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


ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_PAST_LIMIT_DAYS = 88  # the forecast API serves roughly the past 92 days; older ranges go to the archive


def fetch_range(lat: float, lon: float, start: str, end: str) -> dict:
    """Hourly rain + daily weather between two local dates (inclusive), e.g. for the days before a field sample.

    Recent dates come from the forecast API (it includes today); older ones from the ERA5-based archive.
    """
    from datetime import date, timedelta

    today = date.today()
    use_forecast = date.fromisoformat(start) >= today - timedelta(days=FORECAST_PAST_LIMIT_DAYS)
    settled = date.fromisoformat(end) < today - timedelta(days=7)
    return get_json(FORECAST_URL if use_forecast else ARCHIVE_URL, {
        "latitude": lat,
        "longitude": lon,
        "hourly": "precipitation",
        "daily": "precipitation_sum,temperature_2m_max,wind_speed_10m_max",
        "start_date": start,
        "end_date": end,
        "timezone": "auto",
    }, ttl=30 * 86400 if settled else 3600)
