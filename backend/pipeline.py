from __future__ import annotations

import hashlib
import inspect
import json
<<<<<<< HEAD
import ssl
import certifi
import urllib.parse
import urllib.request
from datetime import datetime, timezone
=======
import time
>>>>>>> bff49ee (chore: save existing agrotrace-ai changes)
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.live_market import fetch_live_mandi_price
from backend.real_yield_model import _build_row, predict_yield_t_ha_batch
from backend.soil_weather import fetch_open_meteo_ground_signals
from backend.step3_ledger import (
    DB,
    rank_candidates_step3,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
HA_TO_ACRE = 2.47105
TONNES_PER_HA_TO_Q_PER_ACRE = 10.0 / HA_TO_ACRE

STATE_BY_REGION: Dict[str, str] = {
    "hassan": "Karnataka",
    "davangere": "Karnataka",
    "davanagere": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysuru": "Karnataka",
    "mysore": "Karnataka",
    "mandya": "Karnataka",
    "chitradurga": "Karnataka",
    "belagavi": "Karnataka",
    "dharwad": "Karnataka",
    "ballari": "Karnataka",
    "kalaburagi": "Karnataka",
    "chikkamagaluru": "Karnataka",
    "dakshina kannada": "Karnataka",
    "pune": "Maharashtra",
    "nashik": "Maharashtra",
    "nagpur": "Maharashtra",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "guntur": "Andhra Pradesh",
    "warangal": "Telangana",
    "ludhiana": "Punjab",
    "jaipur": "Rajasthan",
    "indore": "Madhya Pradesh",
    "ahmedabad": "Gujarat",
    "lucknow": "Uttar Pradesh",
}

_ANALYZE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_ANALYZE_TTL_SEC = 180.0
_CROP_PROFILES_CACHE: Optional[List[Dict[str, Any]]] = None


def _load_crop_profiles() -> List[Dict[str, Any]]:
    global _CROP_PROFILES_CACHE
    if _CROP_PROFILES_CACHE is not None:
        return _CROP_PROFILES_CACHE
    path = DATA / "crop_profiles.json"
    if not path.exists():
        _CROP_PROFILES_CACHE = []
        return _CROP_PROFILES_CACHE
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        profiles = raw.get("crops") or raw.get("profiles") or []
    elif isinstance(raw, list):
        profiles = raw
    else:
        profiles = []
    _CROP_PROFILES_CACHE = [p for p in profiles if isinstance(p, dict)]
    return _CROP_PROFILES_CACHE


<<<<<<< HEAD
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
=======
def _cache_key(
    plot_input: Dict[str, Any],
    force_refresh: bool,
    top_n: int,
    use_live_supabase: bool,
    db: str | Path,
) -> str:
    payload = json.dumps(
        {
            "plot_input": plot_input,
            "force_refresh": force_refresh,
            "top_n": top_n,
            "use_live_supabase": use_live_supabase,
            "db": str(db),
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_step1_2(plot_input: Dict[str, Any], force_refresh: bool = False) -> Dict[str, Any]:
    region = str(plot_input.get("region") or "Davangere").strip()
    state = str(
        plot_input.get("state")
        or STATE_BY_REGION.get(region.lower())
        or "Karnataka"
    ).strip()
    season = str(plot_input.get("season") or "Rabi").strip()
    area = max(float(plot_input.get("area_acres") or 1.0), 0.1)
    budget = float(plot_input.get("budget_inr") or 45000.0)
>>>>>>> bff49ee (chore: save existing agrotrace-ai changes)

    try:
        signals = fetch_open_meteo_ground_signals(region=region, state=state)
    except Exception:
        signals = {}

    rainfall_mm = float(signals.get("rainfall_mm") or 40.0)
    temp_c = float(signals.get("temp_c") or 26.0)
    soil_ph = float(signals.get("soil_ph") or 6.8)

    profiles = _load_crop_profiles()
    candidates: List[Dict[str, Any]] = []
    batch_rows: List[Dict[str, Any]] = []
    fallbacks_q_pa: List[float] = []

    for prof in profiles:
        cname = str(prof.get("crop_name") or prof.get("name") or "").strip()
        if not cname:
            continue
        seasons = prof.get("seasons") or prof.get("season")
        if isinstance(seasons, list) and seasons:
            normalized = {str(s).lower() for s in seasons}
            if season.lower() not in normalized and "all" not in normalized and "year-round" not in normalized:
                continue

        base_y = prof.get("base_yield_quintals_per_acre")
        fallback_q_pa = float(base_y) if base_y is not None else 18.0
        fallback_t_ha = fallback_q_pa / TONNES_PER_HA_TO_Q_PER_ACRE

        cost_per_acre = float(prof.get("cost_per_acre_inr") or prof.get("input_cost_per_acre") or 12000.0)
        est_cost = round(cost_per_acre * area, 2)

        try:
            market = fetch_live_mandi_price(
                crop_name=cname,
                state=state,
                district=region,
                force_refresh=force_refresh,
            )
        except Exception:
            market = {}

        price_q = float(
            (market or {}).get("modal_price_per_quintal")
            or prof.get("price_per_quintal_inr")
            or 2200.0
        )

        candidates.append((prof, cname, est_cost, price_q))
        fallbacks_q_pa.append(fallback_q_pa)
        batch_rows.append(
            _build_row(
                crop_name=cname,
                region=region,
                state=state,
                state_name=state,
                season=season,
                area_acres=area,
                rainfall_mm=rainfall_mm,
                temp_c=temp_c,
                soil_ph=soil_ph,
                fallback_yield_t_ha=fallback_t_ha,
                kwargs={"district": region, "district_name": region},
            )
        )

    xgb_preds = predict_yield_t_ha_batch(batch_rows)
    crop_rows: List[Dict[str, Any]] = []

    for (prof, cname, est_cost, price_q), fallback_q_pa, pred in zip(
        candidates, fallbacks_q_pa, xgb_preds
    ):
        xgb_t_ha = float(pred.get("yield_t_ha") or (fallback_q_pa / TONNES_PER_HA_TO_Q_PER_ACRE))
        xgb_q_pa = xgb_t_ha * TONNES_PER_HA_TO_Q_PER_ACRE
        blended_q_pa = (0.7 * xgb_q_pa + 0.3 * fallback_q_pa) if xgb_q_pa > 0 else fallback_q_pa

        y_low = round(blended_q_pa * 0.85 * area, 1)
        y_exp = round(blended_q_pa * area, 1)
        y_high = round(blended_q_pa * 1.15 * area, 1)
        expected_revenue = round(y_exp * price_q, 2)
        net_profit = round(expected_revenue - est_cost, 2)

        flags: List[str] = []
        if est_cost > budget and budget > 0:
            flags.append("exceeds_budget")

        crop_rows.append(
            {
                "crop_name": cname,
                "category": prof.get("category") or "Field Crop",
                "price_per_quintal_inr": round(price_q, 2),
                "estimated_cost_inr": est_cost,
                "expected_revenue_inr": expected_revenue,
                "expected_net_profit_inr": net_profit,
                "yield_range": [round(blended_q_pa * 0.85, 1), round(blended_q_pa * 1.15, 1)],
                "yield_range_quintals": {"low": y_low, "expected": y_exp, "high": y_high},
                "xgb_predicted_t_ha": round(xgb_t_ha, 3),
                "yield_source": pred.get("source", "xgboost_real_yield_v1"),
                "risk_flags": flags,
                "perishability": prof.get("perishability")
                or ("high" if prof.get("category") in ("Horticulture", "Leafy Vegetable") else "low"),
            }
        )

    return {
        "plot_id": plot_input.get("plot_id", "CUSTOM-PLOT"),
        "region": region,
        "state": state,
        "season": season,
        "area_acres": area,
        "budget_inr": budget,
        "ground_signals": signals,
        "candidates": crop_rows,
    }


def _call_run_step1_2(
    plot_input: Dict[str, Any],
    force_refresh: bool = False,
    db: str | Path = DB,
) -> Dict[str, Any]:
    sig = inspect.signature(run_step1_2)
    kwargs: Dict[str, Any] = {}
    if "force_refresh" in sig.parameters:
        kwargs["force_refresh"] = force_refresh
    if "db" in sig.parameters:
        kwargs["db"] = db
    return run_step1_2(plot_input, **kwargs)



def _ensure_candidate_fit_scores(candidates: list[dict], weather: dict | None = None) -> list[dict]:
    if not candidates:
        return candidates
    yields = [float(c.get("xgb_predicted_t_ha") or 0.0) for c in candidates]
    max_y = max(yields) if any(y > 0 for y in yields) else 1.0
    rain = float((weather or {}).get("forecast_rain_mm") or 0.0)
    out = []
    for c in candidates:
        row = dict(c)
        raw_fit = row.get("fit_score")
        if raw_fit is None:
            for k in ("agronomic_fit", "suitability_score", "fit", "fit_pct", "overall_score_pct"):
                if row.get(k) is not None:
                    v = float(row[k])
                    raw_fit = v / 100.0 if v > 1.0 else v
                    break
        if raw_fit is None:
            y_norm = max(0.0, min(1.0, float(row.get("xgb_predicted_t_ha") or 0.0) / max_y))
            perish = str(row.get("perishability") or "").lower()
            rain_adj = -0.08 if (rain > 120 and perish in {"high", "very_high"}) else 0.0
            raw_fit = round(max(0.20, min(0.95, 0.45 + 0.45 * y_norm + rain_adj)), 3)
        row["fit_score"] = max(0.0, min(1.0, float(raw_fit)))
        out.append(row)
    return out


def analyze_plot(
    plot_input: Dict[str, Any],
    force_refresh: bool = False,
    top_n: int = 5,
    use_live_supabase: bool = True,
    db: str | Path = DB,
) -> Dict[str, Any]:
    key = _cache_key(plot_input, force_refresh, top_n, use_live_supabase, db)
    now = time.monotonic()
    if not force_refresh and key in _ANALYZE_CACHE:
        ts, cached = _ANALYZE_CACHE[key]
        if now - ts < _ANALYZE_TTL_SEC:
            return cached

    step1_2 = _call_run_step1_2(plot_input, force_refresh=force_refresh, db=db)
    region = step1_2["region"]
    state = step1_2["state"]
    area_acres = float(step1_2["area_acres"])
    budget_inr = float(step1_2["budget_inr"])
    weather = step1_2.get("ground_signals") or {}

    candidates_with_fit = _ensure_candidate_fit_scores(step1_2["candidates"], weather=weather)
    ranked_all = rank_candidates_step3(
        candidates=candidates_with_fit,
        region=region,
        area_acres=area_acres,
        budget_inr=budget_inr,
        state=state,
        weather=weather,
        force_refresh=force_refresh,
        db=db,
    )
    ranked = ranked_all[:top_n] if top_n else ranked_all

    result = {
        **step1_2,
        "all_ranked_crops": ranked_all,
        "ranked_crops": ranked,
        "step3_ranked_crops": ranked,
    }
    _ANALYZE_CACHE[key] = (time.monotonic(), result)
    return result


def approve_crop(
    crop_name: str,
    plot_id: str,
    region: str,
    area_acres: float,
    season: str = "Rabi",
    state: str = "Karnataka",
    db: str | Path = DB,
) -> Dict[str, Any]:
    """Commit an approved crop allocation to the regional ledger and clear cache."""
    import backend.step3_ledger as s3

    _ANALYZE_CACHE.clear()
    acres = float(area_acres)

    for fn_name in ("record_approval", "on_approve"):
        fn = getattr(s3, fn_name, None)
        if not callable(fn):
            continue
        sig = inspect.signature(fn)
        params = sig.parameters
        kwargs: Dict[str, Any] = {}
        if "state" in params:
            kwargs["state"] = state
        if "season" in params:
            kwargs["season"] = season
        if "db" in params:
            kwargs["db"] = db
        try:
            res = fn(crop_name, plot_id, region, acres, **kwargs)
            if isinstance(res, dict):
                return res
            return {
                "crop_name": crop_name,
                "plot_id": plot_id,
                "region": region,
                "area_acres": acres,
                "saturation_pct": res,
            }
        except TypeError:
            continue

    raise RuntimeError("No compatible approval handler found in backend.step3_ledger")


def simulate_crop(
    analysis: Dict[str, Any],
    crop_name: str,
    extra_acres_list: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Run regional oversupply stress scenarios for a crop."""
    import backend.step3_ledger as s3

    region = str((analysis or {}).get("region") or "Davangere")
    state = str((analysis or {}).get("state") or "Karnataka")
    constraints = (analysis or {}).get("constraints") or {}
    area_acres = float(constraints.get("area_acres") or (analysis or {}).get("area_acres") or 1.0)
    budget_inr = float(constraints.get("budget_inr") or (analysis or {}).get("budget_inr") or 45000.0)

    candidates = (
        (analysis or {}).get("all_ranked_crops")
        or (analysis or {}).get("step3_ranked_crops")
        or (analysis or {}).get("ranked_crops")
        or (analysis or {}).get("candidates")
        or []
    )
    crop_row = next(
        (c for c in candidates if str(c.get("crop_name", "")).lower() == str(crop_name).lower()),
        {"crop_name": crop_name},
    )

<<<<<<< HEAD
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
=======
    fn = getattr(s3, "simulate_oversupply_scenarios", None) or getattr(s3, "simulate", None)
    if callable(fn):
        sig = inspect.signature(fn)
        kwargs: Dict[str, Any] = {}
        if "state" in sig.parameters:
            kwargs["state"] = state
        if "area_acres" in sig.parameters:
            kwargs["area_acres"] = area_acres
        if "budget_inr" in sig.parameters:
            kwargs["budget_inr"] = budget_inr
        if "extra_acres_list" in sig.parameters and extra_acres_list is not None:
            kwargs["extra_acres_list"] = extra_acres_list
        try:
            res = fn(crop_row, region, **kwargs) if "region" in str(sig) else fn(analysis, crop_name)
            if isinstance(res, dict):
                return res
        except Exception:
            pass

    price_q = float(
        crop_row.get("live_price_per_quintal_inr")
        or crop_row.get("price_per_quintal_inr")
        or 2000.0
    )
    cost_inr = float(crop_row.get("estimated_cost_inr") or 12000.0 * area_acres)
    yr = crop_row.get("yield_range_quintals") or {}
    exp_q = float(yr.get("expected") or (15.0 * area_acres))
    break_even = round(cost_inr / max(exp_q, 0.1), 2)
    steps = extra_acres_list or [0, 25, 50, 100, 200]
    scenarios = []
    for extra in steps:
        factor = max(0.55, 1.0 - (float(extra) / 600.0))
        sim_price = round(price_q * factor, 2)
        profit = round((sim_price * exp_q) - cost_inr, 2)
        scenarios.append({"extra_acres": extra, "price_per_quintal": sim_price, "profit": profit})
    return {"crop_name": crop_name, "region": region, "break_even_price": break_even, "scenarios": scenarios}
>>>>>>> bff49ee (chore: save existing agrotrace-ai changes)
