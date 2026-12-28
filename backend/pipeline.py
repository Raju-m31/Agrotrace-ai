from __future__ import annotations

import inspect
import json
import ssl
import certifi
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.live_market import fetch_live_mandi_price
from backend.real_yield_model import predict_yield_t_ha
from backend.soil_weather import fetch_open_meteo_ground_signals
from backend.step3_ledger import (
    DB,
    get_crop_saturation,
    on_approve,
    rank_candidates_step3,
    simulate_oversupply_scenarios,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
HA_TO_ACRE = 2.47105
TONNES_PER_HA_TO_Q_PER_ACRE = 10.0 / HA_TO_ACRE  # 1 t/ha == 10 q/ha

STATE_BY_REGION: Dict[str, str] = {
    "hassan": "Karnataka",
    "chitradurga": "Karnataka",
    "davangere": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysuru": "Karnataka",
    "belagavi": "Karnataka",
    "hubballi": "Karnataka",
    "kolar": "Karnataka",
    "mandya": "Karnataka",
    "tumakuru": "Karnataka",
    "shivamogga": "Karnataka",
    "pune": "Maharashtra",
    "nashik": "Maharashtra",
    "nagpur": "Maharashtra",
    "lucknow": "Uttar Pradesh",
    "ludhiana": "Punjab",
    "indore": "Madhya Pradesh",
    "ludhiana": "Punjab",
    "amritsar": "Punjab",
    "karnal": "Haryana",
    "hisar": "Haryana",
    "meerut": "Uttar Pradesh",
    "varanasi": "Uttar Pradesh",
    "indore": "Madhya Pradesh",
    "bhopal": "Madhya Pradesh",
    "nagpur": "Maharashtra",
    "nashik": "Maharashtra",
    "pune": "Maharashtra",
    "jaipur": "Rajasthan",
    "jodhpur": "Rajasthan",
    "ahmedabad": "Gujarat",
    "rajkot": "Gujarat",
    "guntur": "Andhra Pradesh",
    "warangal": "Telangana",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "thanjavur": "Tamil Nadu",
    "burdwan": "West Bengal",
    "siliguri": "West Bengal",
    "patna": "Bihar",
    "cuttack": "Odisha",
    "jorhat": "Assam",
    "shimla": "Himachal Pradesh",
}

LEAFY_EXTRA_PROFILES: List[Dict[str, Any]] = [
    {
        "crop_name": "Palak (Spinach)",
        "category": "Leafy Vegetable",
        "min_ph": 6.0,
        "max_ph": 7.5,
        "ideal_nitrogen": 180,
        "ideal_temp_c": 22.0,
        "ideal_rain_mm": 25.0,
        "water_need": "medium",
        "seasons": ["Rabi", "Kharif", "Summer"],
        "base_yield_quintals_per_acre": 55.0,
        "base_cost_inr_per_acre": 7500,
        "perishability": "high",
        "duration_days": 35,
    },
    {
        "crop_name": "Methi (Fenugreek Leaves)",
        "category": "Leafy Vegetable",
        "min_ph": 6.0,
        "max_ph": 7.5,
        "ideal_nitrogen": 140,
        "ideal_temp_c": 21.0,
        "ideal_rain_mm": 18.0,
        "water_need": "low",
        "seasons": ["Rabi", "Summer"],
        "base_yield_quintals_per_acre": 42.0,
        "base_cost_inr_per_acre": 6800,
        "perishability": "high",
        "duration_days": 30,
    },
    {
        "crop_name": "Coriander (Leaves)",
        "category": "Leafy Vegetable",
        "min_ph": 6.2,
        "max_ph": 7.6,
        "ideal_nitrogen": 150,
        "ideal_temp_c": 22.5,
        "ideal_rain_mm": 20.0,
        "water_need": "low",
        "seasons": ["Rabi", "Kharif", "Summer"],
        "base_yield_quintals_per_acre": 38.0,
        "base_cost_inr_per_acre": 7200,
        "perishability": "high",
        "duration_days": 40,
    },
    {
        "crop_name": "Amaranth (Keerai)",
        "category": "Leafy Vegetable",
        "min_ph": 5.8,
        "max_ph": 7.5,
        "ideal_nitrogen": 165,
        "ideal_temp_c": 27.0,
        "ideal_rain_mm": 30.0,
        "water_need": "medium",
        "seasons": ["Rabi", "Kharif", "Summer"],
        "base_yield_quintals_per_acre": 60.0,
        "base_cost_inr_per_acre": 6500,
        "perishability": "high",
        "duration_days": 30,
    },

]


def _load_json(name: str, default: Any) -> Any:
    path = DATA / name
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def resolve_state_for_region(region: str, explicit_state: str | None = None) -> str:
    if explicit_state and explicit_state.strip():
        return explicit_state.strip()
    key = (region or "").strip().lower()
    for r_key, st_name in STATE_BY_REGION.items():
        if r_key in key:
            return st_name
    return "Karnataka"


def _fetch_live_weather_7d(lat: float, lon: float) -> Dict[str, Any]:
    """Fetch current conditions and a 7-day forecast from Open-Meteo."""
    params = urllib.parse.urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,weather_code,wind_speed_10m"
            ),
            "daily": (
                "temperature_2m_max,temperature_2m_min,precipitation_sum,"
                "precipitation_probability_max,weather_code,wind_speed_10m_max"
            ),
            "forecast_days": "7",
            "timezone": "auto",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "AgroTraceAI/1.0"})

    ssl_context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, context=ssl_context, timeout=8) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    daily = payload.get("daily") or {}
    current = payload.get("current") or {}

    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    rain = daily.get("precipitation_sum") or []
    rain_probability = daily.get("precipitation_probability_max") or []
    weather_codes = daily.get("weather_code") or []
    wind = daily.get("wind_speed_10m_max") or []
    dates = daily.get("time") or []

    valid_max = [float(v) for v in tmax if v is not None]
    valid_min = [float(v) for v in tmin if v is not None]
    valid_rain = [float(v) for v in rain if v is not None]

    avg_temp = (
        round(
            (
                sum(valid_max) / len(valid_max)
                + sum(valid_min) / len(valid_min)
            ) / 2.0,
            1,
        )
        if valid_max and valid_min else 25.0
    )
    max_7d = round(max(valid_max), 1) if valid_max else 31.0
    rain_7d = round(sum(valid_rain), 1) if valid_rain else 12.0

    forecast = []
    for i, day in enumerate(dates):
        forecast.append({
            "date": day,
            "temp_max_c": tmax[i] if i < len(tmax) else None,
            "temp_min_c": tmin[i] if i < len(tmin) else None,
            "rain_mm": rain[i] if i < len(rain) else None,
            "rain_probability_pct": (
                rain_probability[i] if i < len(rain_probability) else None
            ),
            "weather_code": weather_codes[i] if i < len(weather_codes) else None,
            "wind_max_kmh": wind[i] if i < len(wind) else None,
        })

    flags = []
    if max_7d >= 36.0:
        flags.append("heat_stress_watch")
    if rain_7d >= 60.0:
        flags.append("heavy_rain_drainage")
    elif rain_7d <= 2.0:
        flags.append("dry_spell_irrigation")

    return {
        "avg_temp_c": avg_temp,
        "max_temp_7d_c": max_7d,
        "forecast_rain_mm": rain_7d,
        "climate_flags": flags,
        "current_temp_c": current.get("temperature_2m"),
        "feels_like_c": current.get("apparent_temperature"),
        "current_humidity_pct": current.get("relative_humidity_2m"),
        "current_precipitation_mm": current.get("precipitation"),
        "current_weather_code": current.get("weather_code"),
        "current_wind_kmh": current.get("wind_speed_10m"),
        "daily_forecast": forecast,
        "source": "open-meteo_live",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }

def _score_crop_agronomic_fit(
    profile: Dict[str, Any],
    season: str,
    water: str,
    soil_ph: float | None,
    nitrogen: float | None,
    avg_temp: float,
    rain_mm: float,
) -> tuple[float, List[str]]:
    score = 0.55
    flags: List[str] = []

    seasons = [str(s).lower() for s in (profile.get("seasons") or ["kharif", "rabi", "summer"])]
    if season.lower() in seasons:
        score += 0.14
    else:
        score -= 0.25
        flags.append("off_season")

    water_req = str(profile.get("water_need") or profile.get("water_requirement") or "medium").lower()
    water_rank = {"low": 1, "medium": 2, "high": 3}
    avail_r = water_rank.get(water.lower(), 2)
    req_r = water_rank.get(water_req, 2)
    if avail_r == req_r:
        score += 0.10
    elif avail_r > req_r:
        score += 0.05
    else:
        score -= 0.18 * (req_r - avail_r)
        flags.append("water_deficit_risk")

    min_ph = profile.get("min_ph")
    max_ph = profile.get("max_ph")
    if soil_ph is not None and min_ph is not None and max_ph is not None:
        lo, hi = float(min_ph), float(max_ph)
        if lo <= float(soil_ph) <= hi:
            mid_ph = (lo + hi) / 2.0
            half_span = max((hi - lo) / 2.0, 0.2)
            score += round(0.06 * (1.0 - min(1.0, abs(float(soil_ph) - mid_ph) / half_span)), 3)
        else:
            score -= 0.15
            flags.append("soil_ph_outside_ideal")

    ideal_t = profile.get("ideal_temp_c")
    if ideal_t is not None:
        t_diff = abs(avg_temp - float(ideal_t))
        if t_diff <= 2.5:
            score += 0.08
        elif t_diff <= 5.5:
            score += 0.03
        else:
            score -= min(0.18, 0.025 * (t_diff - 5.0))
            flags.append("temp_suboptimal")

    ideal_r = profile.get("ideal_rain_mm")
    if ideal_r is not None:
        r_diff = abs(rain_mm - float(ideal_r))
        if r_diff <= 15.0:
            score += 0.04
        elif r_diff > 45.0:
            score -= 0.06

    ideal_n = profile.get("ideal_nitrogen")
    if nitrogen is not None and ideal_n is not None and float(ideal_n) > 0:
        n_ratio = float(nitrogen) / float(ideal_n)
        if 0.75 <= n_ratio <= 1.30:
            score += 0.04
        elif n_ratio < 0.60:
            score -= 0.06
            flags.append("low_soil_nitrogen")

    return round(max(0.12, min(0.97, score)), 3), flags


def run_step1_2(plot_input: Dict[str, Any], force_refresh: bool = False, db: str | Path = DB) -> Dict[str, Any]:
    region = str(plot_input.get("region") or plot_input.get("place_name") or "Hassan").strip()
    state = resolve_state_for_region(region, plot_input.get("state"))
    region_code = str(plot_input.get("region_code") or f"IN-{state[:4].upper()}-{region}")
    area = float(plot_input.get("area_acres") or 2.0)
    budget = float(plot_input.get("budget_inr") or 50000.0)
    water = str(plot_input.get("water_availability") or "medium").lower()
    season = str(plot_input.get("season") or "Rabi")

    presets = _load_json("plots_and_soil_presets.json", [])
    preset = next(
        (
            p
            for p in presets
            if p.get("plot_id") == plot_input.get("plot_id")
            or str(p.get("region", "")).lower() == region.lower()
        ),
        presets[0] if presets else {},
    )

    lat = plot_input.get("lat") if plot_input.get("lat") is not None else preset.get("lat")
    lon = plot_input.get("lon") if plot_input.get("lon") is not None else preset.get("lon")

    soil_idx = preset.get("regional_soil_index") or {}
    soil_ph = plot_input.get("soil_ph") if plot_input.get("soil_ph") is not None else soil_idx.get("ph")
    nitrogen = plot_input.get("nitrogen") if plot_input.get("nitrogen") is not None else soil_idx.get("nitrogen")
    phosphorus = plot_input.get("phosphorus") if plot_input.get("phosphorus") is not None else soil_idx.get("phosphorus")
    potassium = plot_input.get("potassium") if plot_input.get("potassium") is not None else soil_idx.get("potassium")

    soil_profile = {
        "ph": soil_ph,
        "nitrogen": nitrogen,
        "phosphorus": phosphorus,
        "potassium": potassium,
    }

    weather: Dict[str, Any] = {
        "avg_temp_c": 24.5,
        "max_temp_7d_c": 30.2,
        "forecast_rain_mm": 14.0,
        "climate_flags": [],
        "source": "fallback_climatology",
    }
    if lat is not None and lon is not None:
        try:
            weather = _fetch_live_weather_7d(float(lat), float(lon))
        except Exception:
            pass
        try:
            ground = fetch_open_meteo_ground_signals(float(lat), float(lon))
            weather.update(ground)
        except Exception:
            pass

    raw_profiles = _load_json("crop_profiles.json", [])
    profiles = (
        list(raw_profiles)
        if isinstance(raw_profiles, list)
        else [{"crop_name": k, **(v if isinstance(v, dict) else {})} for k, v in raw_profiles.items()]
    )

    existing_low = {str(p.get("crop_name") or "").lower() for p in profiles}
    for lp in LEAFY_EXTRA_PROFILES:
        if not any(lp["crop_name"].split("(")[0].strip().lower() in ex for ex in existing_low):
            profiles.append(lp)

    candidates: List[Dict[str, Any]] = []
    mandi_prices: Dict[str, Dict[str, Any]] = {}
    for prof in profiles:
        cname = str(prof.get("crop_name") or "").strip()
        if not cname:
            continue

        cost_per_acre = float(
            prof.get("base_cost_inr_per_acre")
            or prof.get("cost_per_acre_inr")
            or 12000.0
        )
        est_cost = round(cost_per_acre * area, 2)

        base_y = prof.get("base_yield_quintals_per_acre")
        fallback_q_pa = float(base_y) if base_y is not None else 18.0
        xgb_t_ha = predict_yield_t_ha(
            state_name=state,
            district_name=region,
            crop_name=cname,
            season=season,
            fallback_yield_t_ha=fallback_q_pa / TONNES_PER_HA_TO_Q_PER_ACRE,
        )
        xgb_q_pa = xgb_t_ha * TONNES_PER_HA_TO_Q_PER_ACRE
        blended_q_pa = (0.7 * xgb_q_pa + 0.3 * fallback_q_pa) if xgb_q_pa > 0 else fallback_q_pa

        y_low = round(blended_q_pa * 0.85 * area, 1)
        y_high = round(blended_q_pa * 1.15 * area, 1)
        y_exp = round(blended_q_pa * area, 1)

        fit, flags = _score_crop_agronomic_fit(
            prof,
            season=season,
            water=water,
            soil_ph=float(soil_ph) if soil_ph is not None else None,
            nitrogen=float(nitrogen) if nitrogen is not None else None,
            avg_temp=float(weather["avg_temp_c"]),
            rain_mm=float(weather["forecast_rain_mm"]),
        )
        if est_cost > budget:
            flags.append("over_budget")

        price_info = fetch_live_mandi_price(cname, state=state, db=db, force_refresh=force_refresh)
        sat_info = get_crop_saturation(region, cname, db=db)

        mandi_prices[cname] = {
            "modal_price_inr": price_info["modal_price_inr_q"],
            "market": price_info.get("market"),
            "arrival_date": price_info.get("arrival_date"),
            "status": price_info.get("source", "live"),
        }

        candidates.append(
            {
                "crop_id": cname,
                "crop_name": cname,
                "category": prof.get("category", "Crop"),
                "fit_score": fit,
                "fit_model": "xgboost_real_yield_v1",
                "estimated_cost_inr": est_cost,
                "yield_range": [round(blended_q_pa * 0.85, 1), round(blended_q_pa * 1.15, 1)],
                "yield_range_quintals": {"low": y_low, "expected": y_exp, "high": y_high},
                "xgb_predicted_t_ha": round(xgb_t_ha, 3),
                "risk_flags": flags,
                "perishability": prof.get("perishability")
                or ("high" if prof.get("category") in ("Horticulture", "Leafy Vegetable") else "low"),
                "duration_days": prof.get("duration_days", 90),
                "live_price_per_quintal_inr": price_info["modal_price_inr_q"],
                "price_source": price_info["source"],
                "price_arrival_date": price_info.get("arrival_date"),
                "price_is_stale": price_info.get("is_stale", False),
                "bundle_price_inr": price_info.get("bundle_price_inr"),
                "saturation_pct": sat_info["saturation_pct"],
                "saturation_status": sat_info["status"],
                "current_acres": sat_info["planted"],
                "max_acres": sat_info["capacity"],
            }
        )

    constraints = {
        "area_acres": area,
        "budget_inr": budget,
        "water_availability": water,
        "season": season,
    }
    return {
        "plot_id": plot_input.get("plot_id", "PLOT-01"),
        "region": region,
        "region_code": region_code,
        "state": state,
        "location": {"region": region, "region_code": region_code, "state": state},
        "coordinates": {"lat": lat, "lon": lon},
        "soil_profile": soil_profile,
        "weather_climate": weather,
        "constraints": constraints,
        "mandi_prices": mandi_prices,
        "crops": candidates,
        "candidate_crops": candidates,
        "ranked_crops": candidates,
    }


def rank_crops(
    payload: Dict[str, Any],
    db: str | Path = DB,
    top_n: int = 5,
    use_live_supabase: bool = True,
) -> List[Dict[str, Any]]:
    _ = use_live_supabase
    candidates = list(payload.get("crops") or payload.get("ranked_crops") or [])
    constraints = payload.get("constraints") or {}
    region = str(payload.get("region") or "Hassan")
    state = str(payload.get("state") or resolve_state_for_region(region))
    area = float(constraints.get("area_acres") or 1.0)
    budget = float(constraints.get("budget_inr") or 0.0)
    weather = payload.get("weather_climate") or {}

    ranked = rank_candidates_step3(
        candidates,
        region=region,
        area_acres=area,
        budget_inr=budget,
        state=state,
        weather=weather,
        db=db,
    )
    return ranked[:top_n] if top_n else ranked


def _call_run_step1_2(
    plot_input: Dict[str, Any],
    force_refresh: bool = False,
    db: str | Path = DB,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    try:
        params = inspect.signature(run_step1_2).parameters
        accepts_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        if accepts_varkw or "force_refresh" in params:
            kwargs["force_refresh"] = force_refresh
        if accepts_varkw or "db" in params:
            kwargs["db"] = db
    except (TypeError, ValueError):
        pass
    return run_step1_2(plot_input, **kwargs)


def analyze_plot(
    plot_input: Dict[str, Any],
    force_refresh: bool = False,
    top_n: int = 5,
    use_live_supabase: bool = True,
    db: str | Path = DB,
) -> Dict[str, Any]:
    step1_2 = _call_run_step1_2(plot_input, force_refresh=force_refresh, db=db)
    candidates = list(step1_2.get("crops") or step1_2.get("candidate_crops") or [])
    ranked = rank_crops(step1_2, db=db, top_n=top_n, use_live_supabase=use_live_supabase)

    return {
        **step1_2,
        "step1_discovered_count": len(candidates),
        "step1_2": {
            "constraints": step1_2["constraints"],
            "candidate_crops": candidates,
        },
        "all_ranked_crops": ranked,
        "step3_ranked_crops": ranked,
        "ranked_crops": ranked,
    }


def approve_crop(
    crop_name: Optional[str] = None,
    plot_id: str = "PLOT-01",
    region: str = "Hassan",
    area_acres: float = 1.0,
    *,
    crop_id: Optional[str] = None,
    sync_supabase: bool = True,
    db: str | Path = DB,
) -> Dict[str, Any]:
    target = crop_id or crop_name or "Crop"
    return on_approve(
        crop_id=target,
        plot_id=plot_id,
        region=region,
        area_acres=area_acres,
        db=db,
        sync_supabase=sync_supabase,
    )


def simulate_crop(
    analysis_obj: Dict[str, Any],
    crop_name: str,
    extra_acres: Tuple[float, ...] = (0.0, 50.0, 150.0, 300.0, 500.0),
    use_live_supabase: bool = True,
    db: str | Path = DB,
) -> Dict[str, Any] | None:
    _ = use_live_supabase
    region = str(analysis_obj.get("region") or "Hassan")
    area = float((analysis_obj.get("constraints") or {}).get("area_acres") or 2.0)
    pool = (
        analysis_obj.get("step3_ranked_crops")
        or analysis_obj.get("ranked_crops")
        or analysis_obj.get("candidate_crops")
        or analysis_obj.get("crops")
        or (analysis_obj.get("step1_2") or {}).get("candidate_crops")
        or []
    )
    target = next((c for c in pool if str(c.get("crop_name", "")).lower() == crop_name.lower()), None)
    if not target:
        return None

    sim = simulate_oversupply_scenarios(target, region=region, area_acres=area, db=db)
    if extra_acres:
        sat_info = get_crop_saturation(region, target.get("crop_name", crop_name), db=db)
        base_planted = float(sat_info["planted"])
        cap = max(float(sat_info["capacity"]), 1.0)
        cost = float(target.get("estimated_cost_inr") or 30000.0)
        yr = target.get("yield_range_quintals") or {}
        exp_q = max(float(yr.get("expected") or 40.0), 1.0)
        base_price = float(target.get("live_price_per_quintal_inr") or 2400.0)
        sim["scenarios"] = [
            {
                "extra_acres": extra,
                "regional_saturation_pct": round(((base_planted + float(extra)) / cap) * 100.0, 1),
                "projected_price_inr_q": round(
                    base_price
                    * max(
                        0.45,
                        1.0 - max(0.0, ((((base_planted + float(extra)) / cap) * 100.0) - 40.0) * 0.0045),
                    ),
                    1,
                ),
                "profit": round(
                    (
                        base_price
                        * max(
                            0.45,
                            1.0 - max(0.0, ((((base_planted + float(extra)) / cap) * 100.0) - 40.0) * 0.0045),
                        )
                        * exp_q
                    )
                    - cost
                ),
            }
            for extra in extra_acres
        ]
    return sim

def analyze_crop_rotation(
    crop_history: List[str],
    soil_profile: Optional[Dict[str, Any]] = None,
    current_season: str = "Rabi",
) -> Dict[str, Any]:
    """Build a conservative, catalogue-wide crop rotation plan.

    Rotation is based on crop identity and broad catalogue groups.
    It does not claim nutrient depletion without suitable soil-test
    units and locally validated reference ranges.
    """
    catalogue = _load_json("handbook_crop_catalog.json", [])
    if not isinstance(catalogue, list):
        catalogue = []

    aliases = {
        "rice paddy": "rice",
        "paddy rice": "rice",
        "sorghum jowar": "sorghum",
        "chickpea bengal gram": "chickpea",
        "bengal gram chickpea": "chickpea",
        "pigeon pea tur arhar": "pigeon pea",
        "pigeon pea toor dal": "pigeon pea",
        "finger millet ragi": "finger millet",
        "pearl millet bajra": "pearl millet",
        "green gram moong": "green gram",
        "black gram urad": "black gram",
        "mustard rapeseed": "mustard",
        "sesame til": "sesame",
        "pumpkin gourd": "pumpkin",
    }

    def clean(value: Any) -> str:
        import re
        return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()

    def canonical(value: Any) -> str:
        key = clean(value)
        return aliases.get(key, key)

    # Keep one catalogue entry per crop identity, while retaining
    # the original catalogue name and category for display.
    unique_crops: List[Dict[str, str]] = []
    seen = set()

    for item in catalogue:
        if not isinstance(item, dict):
            continue
        name = str(item.get("crop_name") or "").strip()
        if not name:
            continue
        key = canonical(name)
        if key in seen:
            continue
        seen.add(key)
        unique_crops.append({
            "crop_name": name,
            "category": str(item.get("category") or "Other"),
            "identity": key,
        })

    history = [
        str(name).strip()
        for name in (crop_history or [])
        if str(name).strip()
    ]
    history_keys = [canonical(name) for name in history]

    def crop_group(name: str) -> str:
        item = next(
            (c for c in unique_crops if c["identity"] == canonical(name)),
            None,
        )
        return item["category"] if item else "Unknown"

    history_groups = [crop_group(name) for name in history]
    recent_keys = history_keys[-2:]
    last_group = history_groups[-1] if history_groups else None

    # Pulse classification uses the catalogue's crop group.
    # This is a broad rotation heuristic, not a claim about every
    # crop's nitrogen-fixation performance.
    def is_pulse(group: str) -> bool:
        return "pulse" in group.lower() or "legume" in group.lower()

    season_order = ["Rabi", "Summer", "Kharif"]
    season = next(
        (s for s in season_order if s.lower() == str(current_season).lower()),
        "Rabi",
    )
    start_index = season_order.index(season)

    plans = []
    simulated_history = list(history_keys)
    simulated_groups = list(history_groups)

    for offset in range(1, 4):
        previous_group = simulated_groups[-1] if simulated_groups else None
        previous_keys = simulated_history[-2:]

        scored = []
        for crop in unique_crops:
            group = crop["category"]
            score = 0.0
            reasons = []

            if crop["identity"] in previous_keys:
                score -= 5.0
                reasons.append("Recently planted crop; repetition discouraged.")

            if previous_group and group == previous_group:
                score -= 2.0
                reasons.append("Same broad crop group as the previous crop.")
            elif previous_group:
                score += 1.0
                reasons.append("Changes the broad crop group.")

            if previous_group and is_pulse(group) and not is_pulse(previous_group):
                score += 1.5
                reasons.append(
                    "Pulse-group option; may support diversification "
                    "when locally suitable."
                )

            if not reasons:
                reasons.append("Catalogue option; check local suitability.")

            scored.append({
                "crop_name": crop["crop_name"],
                "category": group,
                "score": round(score, 2),
                "reasons": reasons,
                "confidence": "Group-level only",
            })

        scored.sort(
            key=lambda item: (
                -item["score"],
                item["crop_name"].casefold(),
            )
        )

        if not scored:
            break

        selected = scored[0]
        selected_season = season_order[(start_index + offset) % len(season_order)]

        plans.append({
            "season": selected_season,
            "recommended_crop": selected["crop_name"],
            "crop_group": selected["category"],
            "reasons": selected["reasons"],
            "confidence": selected["confidence"],
            "alternatives": scored[1:6],
            "candidates_considered": len(scored),
        })

        simulated_history.append(canonical(selected["crop_name"]))
        simulated_groups.append(selected["category"])

    soil = soil_profile or {}
    measured_soil = {
        key: soil.get(key)
        for key in ("ph", "nitrogen", "phosphorus", "potassium")
        if soil.get(key) is not None
    }

    return {
        "catalogue_entries": len(catalogue),
        "unique_rotation_candidates": len(unique_crops),
        "history": history,
        "history_groups": history_groups,
        "repeated_recent_crops": [
            name for name in history
            if history_keys.count(canonical(name)) > 1
        ],
        "plans": plans,
        "soil_measurements_available": measured_soil,
        "nutrient_diagnosis": (
            "Not assessed: compatible soil-test units and local reference "
            "ranges are required before identifying nutrient depletion."
        ),
        "method_note": (
            "Suggestions use crop identity and broad catalogue groups. "
            "Validate crop suitability, season, rotation interval and "
            "soil requirements with local agricultural guidance."
        ),
    }
