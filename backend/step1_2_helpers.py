"""Raju: Helper utilities for plot resolution, Open-Meteo weather fetch, soil fallback, and ML scoring."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import requests
from sklearn.ensemble import RandomForestClassifier

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def load_json(filename: str) -> Any:
    """Load a JSON file from the data/ directory."""
    with open(DATA_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def geocode_place(place_name: str) -> dict[str, Any] | None:
    """Look up latitude, longitude, and region for any place name via Open-Meteo geocoding."""
    if not place_name or not place_name.strip():
        return None
    try:
        resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={
                "name": place_name.strip(),
                "count": 1,
                "language": "en",
                "format": "json",
            },
            timeout=5,
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if not results:
            return None
        top = results[0]
        return {
            "lat": float(top["latitude"]),
            "lon": float(top["longitude"]),
            "region": top.get("admin2") or top.get("admin1") or top.get("name") or place_name.strip(),
            "resolved_name": top.get("name", place_name.strip()),
        }
    except Exception:
        return None


def resolve_plot_and_soil(plot_input: dict[str, Any]) -> dict[str, Any]:
    """Resolve any coordinates, place name, or plot preset plus soil profile with safe fallbacks."""
    presets = load_json("plots_and_soil_presets.json")
    default_preset = presets[0] if presets else {
        "plot_id": "KA-BLR-01",
        "label": "Devanahalli Cluster Plot (South Interior - Bengaluru Rural)",
        "region": "Bengaluru Rural",
        "lat": 13.2846,
        "lon": 77.6078,
        "regional_soil_index": {"ph": 6.4, "nitrogen": 210, "phosphorus": 18, "potassium": 195},
    }

    region_soil_map = {
        p["region"]: p["regional_soil_index"]
        for p in presets
        if p.get("region") and p.get("regional_soil_index")
    }

    matched = next(
        (p for p in presets if plot_input.get("plot_id") and p.get("plot_id") == plot_input.get("plot_id")),
        None,
    )
    geocoded = None

    has_coords = plot_input.get("lat") is not None and plot_input.get("lon") is not None
    if not has_coords and not matched and plot_input.get("place_name"):
        geocoded = geocode_place(str(plot_input["place_name"]))

    if has_coords:
        lat = float(plot_input["lat"])
        lon = float(plot_input["lon"])
        plot_id = plot_input.get("plot_id") or "CUSTOM-COORD"
        region = plot_input.get("region") or (matched["region"] if matched else "Custom Coordinates")
    elif geocoded:
        lat = geocoded["lat"]
        lon = geocoded["lon"]
        slug = "".join(ch if ch.isalnum() else "_" for ch in geocoded["resolved_name"]).upper()[:12]
        plot_id = plot_input.get("plot_id") or f"LOC-{slug}"
        region = plot_input.get("region") or geocoded["region"]
    elif matched:
        lat = float(matched["lat"])
        lon = float(matched["lon"])
        plot_id = matched["plot_id"]
        region = plot_input.get("region") or matched["region"]
    else:
        lat = float(default_preset["lat"])
        lon = float(default_preset["lon"])
        plot_id = plot_input.get("plot_id") or default_preset["plot_id"]
        region = plot_input.get("region") or default_preset["region"]

    base_soil = (
        (matched or {}).get("regional_soil_index")
        or region_soil_map.get(region)
        or default_preset["regional_soil_index"]
    )
    custom_soil = plot_input.get("soil_profile") or {}
    has_lab_soil = all(
        custom_soil.get(k) is not None for k in ("ph", "nitrogen", "phosphorus", "potassium")
    )

    soil_profile = {
        "source": "farmer_or_agropad_input" if has_lab_soil else "regional_soil_index_fallback",
        "ph": float(custom_soil.get("ph") if custom_soil.get("ph") is not None else base_soil["ph"]),
        "nitrogen": float(
            custom_soil.get("nitrogen") if custom_soil.get("nitrogen") is not None else base_soil["nitrogen"]
        ),
        "phosphorus": float(
            custom_soil.get("phosphorus") if custom_soil.get("phosphorus") is not None else base_soil["phosphorus"]
        ),
        "potassium": float(
            custom_soil.get("potassium") if custom_soil.get("potassium") is not None else base_soil["potassium"]
        ),
        "moisture_pct": float(
            custom_soil.get("moisture_pct") if custom_soil.get("moisture_pct") is not None else 24.0
        ),
    }

    return {
        "plot_id": plot_id,
        "region": region,
        "coordinates": {"lat": lat, "lon": lon},
        "soil_profile": soil_profile,
        "agropad_ready": True,
    }


def fetch_weather_climate(lat: float, lon: float) -> dict[str, Any]:
    """Fetch short-term forecast & climate signals from Open-Meteo for any (lat, lon) with fallback."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m",
        "daily": "temperature_2m_max,precipitation_sum",
        "forecast_days": 7,
    }
    try:
        resp = requests.get(url, params=params, timeout=5)
        resp.raise_for_status()
        payload = resp.json()

        current = payload.get("current", {})
        daily = payload.get("daily", {})
        temps = daily.get("temperature_2m_max") or [28.0]
        rains = daily.get("precipitation_sum") or [0.0]

        avg_temp = round(float(current.get("temperature_2m", np.mean(temps))), 1)
        max_temp = round(float(np.max(temps)), 1)
        rain_sum = round(float(np.sum(rains)), 1)

        climate_flags = []
        if max_temp >= 33.0:
            climate_flags.append("high_temp_stress_window")
        if rain_sum < 10.0:
            climate_flags.append("low_rainfall_dry_spell_risk")
        if not climate_flags:
            climate_flags.append("favorable_near_term_weather")

        return {
            "source": "open_meteo_live",
            "avg_temp_c": avg_temp,
            "max_temp_7d_c": max_temp,
            "forecast_rain_mm": rain_sum,
            "climate_flags": climate_flags,
        }
    except Exception:
        return {
            "source": "offline_weather_fallback",
            "avg_temp_c": 24.8,
            "max_temp_7d_c": 31.0,
            "forecast_rain_mm": 38.0,
            "climate_flags": ["mild_dry_spell_risk"],
        }


def build_and_score_crops(
    constraints: dict[str, Any],
    soil_profile: dict[str, Any],
    weather: dict[str, Any],
    top_k: int | None = 6,
) -> list[dict[str, Any]]:
    """Train a multi-crop Random Forest on rich synthetic agronomic profiles and score candidates."""
    crop_profiles = load_json("crop_profiles.json")
    water_map = {"low": 0.0, "medium": 1.0, "high": 2.0}
    season_map = {"Kharif": 0.0, "Rabi": 1.0, "Summer": 2.0}

    water_str = str(constraints.get("water_availability", "medium")).lower()
    water_val = water_map.get(water_str, 1.0)
    season_str = str(constraints.get("season", "Rabi")).capitalize()
    season_val = season_map.get(season_str, 1.0)
    area_acres = max(float(constraints.get("area_acres", 1.0)), 0.1)
    budget_inr = float(constraints.get("budget_inr", 50000))

    rng = np.random.default_rng(42)
    X_train, y_cls = [], []

    for idx, profile in enumerate(crop_profiles):
        ideal_ph = (profile.get("min_ph", 5.8) + profile.get("max_ph", 7.4)) / 2.0
        ideal_n = float(profile.get("ideal_nitrogen", 205.0))
        ideal_temp = float(profile.get("ideal_temp_c", 26.0))
        ideal_rain = float(profile.get("ideal_rain_mm", 35.0))
        ideal_water = water_map.get(str(profile.get("water_need", "medium")).lower(), 1.0)
        valid_seasons = profile.get("seasons") or ["Kharif", "Rabi"]

        for _ in range(120):
            ph = float(np.clip(rng.normal(ideal_ph, 0.45), 4.8, 8.8))
            n = float(np.clip(rng.normal(ideal_n, 28.0), 120.0, 320.0))
            temp = float(np.clip(rng.normal(ideal_temp, 2.5), 16.0, 38.0))
            rain = float(np.clip(rng.normal(ideal_rain, 15.0), 0.0, 160.0))
            w = float(np.clip(rng.normal(ideal_water, 0.4), 0.0, 2.0))
            s_choice = str(rng.choice(valid_seasons))
            s_val = season_map.get(s_choice, 1.0)

            X_train.append([ph, n, temp, rain, w, s_val])
            y_cls.append(idx)

    clf = RandomForestClassifier(n_estimators=80, max_depth=10, random_state=42)
    clf.fit(X_train, y_cls)

    avg_temp = float(weather.get("avg_temp_c", 25.0))
    max_temp_7d = float(weather.get("max_temp_7d_c", avg_temp))
    rain_mm = float(weather.get("forecast_rain_mm", 25.0))

    is_cold_unviable = avg_temp < 8.0 or max_temp_7d < 10.0
    is_heat_unviable = avg_temp > 42.0 or max_temp_7d > 45.0
    is_climate_unviable = is_cold_unviable or is_heat_unviable

    query_x = [[
        soil_profile["ph"],
        soil_profile["nitrogen"],
        avg_temp,
        rain_mm,
        water_val,
        season_val,
    ]]
    probs = clf.predict_proba(query_x)[0]
    max_prob = float(np.max(probs)) if len(probs) > 0 else 0.5

    scored = []
    for idx, profile in enumerate(crop_profiles):
        cname = profile["crop_name"]
        raw_prob = float(probs[idx]) if idx < len(probs) else 0.05
        norm_prob = raw_prob / max(max_prob, 1e-6)

        valid_seasons = profile.get("seasons") or ["Kharif", "Rabi"]
        in_season = season_str in valid_seasons
        season_factor = 1.0 if in_season else 0.82

        cost_per_acre = float(profile.get("base_cost_inr_per_acre", 6000.0))
        est_cost = int(round(cost_per_acre * area_acres))

        risk_flags = []
        risk_reasons = []

        if is_cold_unviable:
            risk_flags.append("cold_stress_unviable")
            risk_reasons.append(
                f"Sub-optimal/freezing temperature (avg {avg_temp}C, 7d max {max_temp_7d}C) prevents viable growth for {cname}."
            )
        elif is_heat_unviable:
            risk_flags.append("extreme_heat_unviable")
            risk_reasons.append(
                f"Extreme heat (avg {avg_temp}C, 7d max {max_temp_7d}C) exceeds survival limits for {cname}."
            )

        if not in_season:
            risk_flags.append("off_season_advisory")
            risk_reasons.append(f"{cname} is typically suited for {'/'.join(valid_seasons)} rather than {season_str}.")

        if est_cost > budget_inr:
            risk_flags.append("budget_exceeded")
            risk_reasons.append(f"Estimated input cost (INR {est_cost:,}) exceeds plot budget (INR {int(budget_inr):,}).")

        if not is_climate_unviable and max_temp_7d >= 32.0 and profile.get("ideal_temp_c", 26.0) <= 25.5:
            risk_flags.append("heat_spike_sensitivity")
            risk_reasons.append(f"Forecast highs up to {max_temp_7d}C exceed {cname}'s ideal thermal window.")

        crop_water_req = water_map.get(str(profile.get("water_need", "medium")).lower(), 1.0)
        if crop_water_req > water_val:
            risk_flags.append("water_constraint_watch")
            risk_reasons.append(
                f"{cname} prefers {profile.get('water_need')} water, while plot availability is {water_str}."
            )

        if not risk_flags:
            risk_flags.append("low_risk")
            risk_reasons.append(
                f"Strong agronomic match for {soil_profile['source']} pH {soil_profile['ph']} and {season_str} weather."
            )

        if is_climate_unviable:
            fit_score = round(float(np.clip(0.05 + 0.08 * norm_prob, 0.05, 0.15)), 2)
            yield_range = {"low": 0.0, "expected": 0.0, "high": 0.0}
        else:
            fit_score = round(float(np.clip((0.48 + 0.46 * norm_prob) * season_factor, 0.35, 0.96)), 2)
            base_yield = float(profile.get("base_yield_quintals_per_acre", 12.0))
            yield_multiplier = 0.80 + 0.35 * norm_prob
            expected_quintals = round(max(1.0, base_yield * area_acres * yield_multiplier), 1)
            yield_range = {
                "low": round(expected_quintals * 0.78, 1),
                "expected": expected_quintals,
                "high": round(expected_quintals * 1.18, 1),
            }

        scored.append({
            "crop_name": cname,
            "category": profile.get("category", "General"),
            "fit_score": fit_score,
            "yield_range_quintals": yield_range,
            "estimated_cost_inr": est_cost,
            "risk_flags": risk_flags,
            "risk_reasons": risk_reasons,
        })

    scored.sort(key=lambda item: item["fit_score"], reverse=True)
    return scored[:top_k] if top_k else scored