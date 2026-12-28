from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict


def fetch_open_meteo_ground_signals(lat: float, lon: float) -> Dict[str, Any]:
    """Fetch surface/root soil moisture, soil temp, and FAO ET0 from Open-Meteo."""
    params = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "hourly": "soil_temperature_0_to_7cm,soil_moisture_0_to_7cm,soil_moisture_7_to_28cm",
            "daily": "et0_fao_evapotranspiration,precipitation_sum",
            "forecast_days": "3",
            "timezone": "auto",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "AgroTraceAI/1.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    hourly = payload.get("hourly") or {}
    daily = payload.get("daily") or {}

    sm_top = [v for v in (hourly.get("soil_moisture_0_to_7cm") or []) if v is not None]
    sm_root = [v for v in (hourly.get("soil_moisture_7_to_28cm") or []) if v is not None]
    st_top = [v for v in (hourly.get("soil_temperature_0_to_7cm") or []) if v is not None]
    et0_vals = [v for v in (daily.get("et0_fao_evapotranspiration") or []) if v is not None]

    return {
        "soil_moisture_top_pct": round((sum(sm_top[:24]) / max(len(sm_top[:24]), 1)) * 100.0, 1) if sm_top else None,
        "soil_moisture_root_pct": round((sum(sm_root[:24]) / max(len(sm_root[:24]), 1)) * 100.0, 1) if sm_root else None,
        "soil_temp_0_7cm_c": round(sum(st_top[:24]) / max(len(st_top[:24]), 1), 1) if st_top else None,
        "et0_mm_day": round(sum(et0_vals) / max(len(et0_vals), 1), 2) if et0_vals else None,
        "weather_fetched_at": datetime.now(timezone.utc).isoformat(),
    }
