"""EPA CyAN: satellite cyanobacteria estimates (cells/mL) for larger US lakes and rivers. Docs: https://www.epa.gov/water-research/cyanobacteria-assessment-network-application-cyan-app"""
from __future__ import annotations

from datetime import datetime, timezone

from ..http import get_json

URL = "https://cyan.epa.gov/cyan/cyano/location/data/{lat:.4f}/{lon:.4f}/all"


def fetch_latest(lat: float, lon: float) -> dict | None:
    """Most recent satellite estimate at a point, or None if the point isn't on a water body CyAN covers."""
    data = get_json(URL.format(lat=lat, lon=lon), ttl=6 * 3600, not_found_ok=True, timeout=20, retries=1)
    outputs = [o for o in (data or {}).get("outputs") or [] if o.get("validCellsCount")]
    if not outputs:
        return None
    o = max(outputs, key=lambda o: o.get("imageDateLong") or 0)
    t = datetime.fromtimestamp(o["imageDateLong"] / 1000, timezone.utc)
    return {
        "location": (data.get("metaInfo") or {}).get("locationName"),
        "cells_ml": o.get("cellConcentration"),
        "max_cells_ml": o.get("maxCellConcentration"),
        "time": t.isoformat(),
        "age_days": round((datetime.now(timezone.utc) - t).total_seconds() / 86400, 1),
        "frequency": o.get("satelliteImageFrequency"),
    }
