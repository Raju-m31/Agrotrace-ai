import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

OPEN_METEO_GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
DATA_GOV_AGMARKNET = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
MANDI_MIRROR_URL = "https://mandi-api.onrender.com/v1/prices"

SESSION = requests.Session()
_RETRY = Retry(total=2, backoff_factor=1.0, status_forcelist=[429, 500, 502, 503, 504])
SESSION.mount("https://", HTTPAdapter(max_retries=_RETRY))


def _load_dotenv_if_present() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv_if_present()


def _slug(value: Optional[str], fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", (value or "").strip())
    return cleaned or fallback


def resolve_location_on_demand(
    place_query: str,
    language: str = "en",
    country_code: Optional[str] = "IN",
) -> Dict[str, Any]:
    query = (place_query or "").strip()
    if not query:
        raise ValueError("place_query cannot be empty.")

    params: Dict[str, Any] = {
        "name": query,
        "count": 1,
        "language": language,
        "format": "json",
    }
    if country_code:
        params["countryCode"] = country_code.upper()

    resp = SESSION.get(OPEN_METEO_GEOCODE, params=params, timeout=(5, 12))
    resp.raise_for_status()
    results = resp.json().get("results") or []
    if not results:
        raise ValueError(f"Could not resolve location: {place_query}")

    loc = results[0]
    cc = (loc.get("country_code") or "XX").upper()
    state = loc.get("admin1") or "UnknownState"
    raw_district = loc.get("admin2") or loc.get("name") or "UnknownDistrict"
    district = re.sub(r"\s+district$", "", raw_district, flags=re.IGNORECASE).strip()
    region_code = f"{cc}-{_slug(state, 'STATE')[:4].upper()}-{_slug(district, 'DIST')}"

    return {
        "name": loc.get("name"),
        "state": state,
        "district": district,
        "country_code": cc,
        "region_code": region_code,
        "latitude": float(loc["latitude"]),
        "longitude": float(loc["longitude"]),
        "elevation_m": float(loc.get("elevation") or 0.0),
        "source": "open_meteo_geocoding_live",
    }


def fetch_live_weather_and_soil_moisture(lat: float, lon: float) -> Dict[str, Any]:
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,precipitation",
        "hourly": "soil_moisture_3_to_9cm,soil_moisture_9_to_27cm,soil_temperature_6cm",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration",
        "forecast_days": 7,
        "timezone": "auto",
    }
    resp = SESSION.get(OPEN_METEO_FORECAST, params=params, timeout=(5, 15))
    resp.raise_for_status()
    data = resp.json()

    current = data.get("current") or {}
    hourly = data.get("hourly") or {}
    daily = data.get("daily") or {}

    sm_9_27 = next((v for v in (hourly.get("soil_moisture_9_to_27cm") or []) if v is not None), None)
    sm_3_9 = next((v for v in (hourly.get("soil_moisture_3_to_9cm") or []) if v is not None), None)
    raw_sm = sm_9_27 if sm_9_27 is not None else sm_3_9
    moisture_pct = (
        round(min(100.0, max(0.0, (float(raw_sm) / 0.45) * 100.0)), 1)
        if raw_sm is not None
        else None
    )

    soil_temp = next((v for v in (hourly.get("soil_temperature_6cm") or []) if v is not None), None)
    rain_vals = [float(v) for v in (daily.get("precipitation_sum") or []) if v is not None]
    et0_vals = [float(v) for v in (daily.get("et0_fao_evapotranspiration") or []) if v is not None]

    return {
        "temp_c": float(current["temperature_2m"]) if current.get("temperature_2m") is not None else None,
        "soil_temp_c": float(soil_temp) if soil_temp is not None else None,
        "humidity_pct": float(current["relative_humidity_2m"]) if current.get("relative_humidity_2m") is not None else None,
        "precipitation_now_mm": float(current["precipitation"]) if current.get("precipitation") is not None else None,
        "rain_7d_mm": round(sum(rain_vals), 1) if rain_vals else None,
        "et0_7d_mm": round(sum(et0_vals), 1) if et0_vals else None,
        "soil_moisture_vol_m3_m3": float(raw_sm) if raw_sm is not None else None,
        "soil_moisture_pct": moisture_pct,
        "source": "open_meteo_forecast_live",
    }


def build_soil_chemistry_record(
    soil_moisture_pct: Optional[float],
    soil_card_override: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    if soil_card_override:
        required = ("soil_ph", "nitrogen", "phosphorus", "potassium")
        missing = [k for k in required if soil_card_override.get(k) is None]
        if missing:
            raise ValueError(f"Missing Soil Health Card fields: {', '.join(missing)}")
        return {
            "soil_ph": float(soil_card_override["soil_ph"]),
            "nitrogen": float(soil_card_override["nitrogen"]),
            "phosphorus": float(soil_card_override["phosphorus"]),
            "potassium": float(soil_card_override["potassium"]),
            "organic_carbon_pct": (
                float(soil_card_override["organic_carbon_pct"])
                if soil_card_override.get("organic_carbon_pct") is not None
                else None
            ),
            "soil_moisture_pct": soil_moisture_pct,
            "source": "soil_health_card_input",
            "status": "verified_input",
        }

    return {
        "soil_ph": None,
        "nitrogen": None,
        "phosphorus": None,
        "potassium": None,
        "organic_carbon_pct": None,
        "soil_moisture_pct": soil_moisture_pct,
        "source": "none",
        "status": "missing_sensor_input",
    }


def _fetch_all_from_mirror(state: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Pulls all available commodities for a state from the mirror in one call."""
    if not state:
        return {}
    try:
        resp = SESSION.get(
            MANDI_MIRROR_URL,
            params={"state": state, "limit": 500},
            timeout=(5, 15),
        )
        resp.raise_for_status()
        payload = resp.json()
        records = (
            payload.get("records")
            or payload.get("data")
            or (payload if isinstance(payload, list) else [])
        )
        out: Dict[str, Dict[str, Any]] = {}
        for rec in records:
            comm = (rec.get("commodity") or "").strip()
            modal = rec.get("modal_price") or rec.get("modalPrice")
            if not comm or modal is None or comm in out:
                continue
            out[comm] = {
                "modal_price_inr": float(modal),
                "market": ", ".join(p for p in [rec.get("market") or rec.get("mandi"), rec.get("district")] if p) or state,
                "arrival_date": rec.get("arrival_date") or rec.get("date"),
                "status": "live_mirror_fallback",
            }
        return out
    except (requests.RequestException, ValueError, TypeError):
        return {}


def fetch_live_mandi_prices(
    commodities: Optional[List[str]] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    If commodities is None or empty, discovers and returns ALL live commodities
    reported for the state/district. Never fabricates prices.
    """
    api_key = os.getenv("DATA_GOV_API_KEY")
    discovered: Dict[str, Dict[str, Any]] = {}

    if api_key:
        params: Dict[str, Any] = {"api-key": api_key, "format": "json", "limit": 500}
        if state:
            params["filters[state]"] = state
        if district:
            params["filters[district]"] = district
        try:
            resp = SESSION.get(DATA_GOV_AGMARKNET, params=params, timeout=(6, 25))
            resp.raise_for_status()
            records = resp.json().get("records") or []
            for rec in records:
                comm = (rec.get("commodity") or "").strip()
                modal = rec.get("modal_price")
                if not comm or modal is None or comm in discovered:
                    continue
                discovered[comm] = {
                    "modal_price_inr": float(modal),
                    "market": ", ".join(p for p in [rec.get("market"), rec.get("district")] if p) or None,
                    "arrival_date": rec.get("arrival_date"),
                    "status": "live",
                }
        except (requests.RequestException, ValueError, TypeError):
            pass

    if not discovered:
        discovered = _fetch_all_from_mirror(state)

    if not commodities:
        return discovered

    wanted = {c.strip().lower(): c for c in commodities}
    by_lower = {k.lower(): v for k, v in discovered.items()}
    return {
        orig: by_lower.get(
            low,
            {"modal_price_inr": None, "market": None, "arrival_date": None, "status": "no_records"},
        )
        for low, orig in wanted.items()
    }


def ingest_plot_step1(
    place_query: str,
    language: str = "en",
    country_code: Optional[str] = "IN",
    soil_card_override: Optional[Dict[str, float]] = None,
    commodities: Optional[List[str]] = None,
) -> Dict[str, Any]:
    location = resolve_location_on_demand(place_query, language=language, country_code=country_code)
    weather = fetch_live_weather_and_soil_moisture(location["latitude"], location["longitude"])
    soil = build_soil_chemistry_record(weather["soil_moisture_pct"], soil_card_override=soil_card_override)
    prices = fetch_live_mandi_prices(
        commodities=commodities,
        state=location.get("state"),
        district=location.get("district"),
    )

    return {
        "location": location,
        "weather": weather,
        "soil": soil,
        "mandi_prices": prices,
    }