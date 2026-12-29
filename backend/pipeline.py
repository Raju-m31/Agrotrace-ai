from __future__ import annotations

NON_CROP_NAMES = {"cow", "ox", "buttery", "ram", "bull", "goat", "sheep"}

def _is_crop_entry(row) -> bool:
    name = (row.get("crop_name") or row.get("commodity") or row.get("name") or "") if isinstance(row, dict) else str(row)
    return name.strip().lower() not in NON_CROP_NAMES


import hashlib
import inspect
import json
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import certifi

from backend.live_market import fetch_live_mandi_price
from backend.real_yield_model import _build_row, predict_yield_t_ha_batch
from backend.soil_weather import fetch_open_meteo_ground_signals
from backend.step3_ledger import (
    DB,
    get_crop_saturation,
    on_approve,
    rank_candidates_step3,
    simulate_oversupply_scenarios,
)

try:
    from backend.step1_2_engine import run_step1_2 as run_step1_2  # type: ignore
except Exception:
    run_step1_2 = None  # type: ignore

try:
    from backend.step3_ledger import rank_crops as rank_crops  # type: ignore
except Exception:
    def rank_crops(payload, db=None, top_n=3, use_live_supabase=True):  # type: ignore
        return list(payload.get("crops") or payload.get("ranked_crops") or [])[:top_n]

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

_ANALYZE_CACHE: Dict[Any, Tuple[float, Dict[str, Any]]] = {}
_ANALYZE_TTL_SEC = 180.0
_CROP_PROFILES_CACHE: Optional[List[Dict[str, Any]]] = None


def _load_json(filename: str, default: Any = None) -> Any:
    path = DATA / filename
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _load_crop_profiles() -> List[Dict[str, Any]]:
    global _CROP_PROFILES_CACHE
    if _CROP_PROFILES_CACHE is not None:
        return _CROP_PROFILES_CACHE
    raw = _load_json("crop_profiles.json", [])
    if isinstance(raw, dict):
        profiles = raw.get("crops") or raw.get("profiles") or []
    elif isinstance(raw, list):
        profiles = raw
    else:
        profiles = []
    _CROP_PROFILES_CACHE = [p for p in profiles if isinstance(p, dict)]
    return _CROP_PROFILES_CACHE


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
            (sum(valid_max) / len(valid_max) + sum(valid_min) / len(valid_min)) / 2.0,
            1,
        )
        if valid_max and valid_min
        else 25.0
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
            "rain_probability_pct": rain_probability[i] if i < len(rain_probability) else None,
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
    score = 0.60
    flags: List[str] = []

    seasons = profile.get("seasons") or profile.get("season")
    if isinstance(seasons, list) and seasons:
        norm = {str(s).lower() for s in seasons}
        if season.lower() in norm or "all" in norm or "year-round" in norm:
            score += 0.15
        else:
            score -= 0.15
            flags.append("off_season_crop")

    ph_range = profile.get("optimal_ph") or profile.get("ph_range")
    if soil_ph is not None and isinstance(ph_range, (list, tuple)) and len(ph_range) == 2:
        lo, hi = float(ph_range[0]), float(ph_range[1])
        if lo <= float(soil_ph) <= hi:
            score += 0.10
        else:
            score -= 0.10
            flags.append("soil_ph_outside_optimal")

    water_req = str(profile.get("water_requirement") or "").lower()
    water_avail = str(water or "").lower()
    if water_req == "high" and water_avail in {"low", "rainfed", "scarce"}:
        score -= 0.15
        flags.append("high_water_demand")
    elif water_req:
        score += 0.05

    if avg_temp >= 36.0:
        score -= 0.05
        flags.append("heat_stress_risk")
    if rain_mm >= 120.0 and str(profile.get("perishability") or "").lower() in {"high", "very_high"}:
        score -= 0.08
        flags.append("excess_rain_perishability")

    return round(max(0.10, min(0.98, score)), 3), flags


def _call_run_step1_2(
    plot_input: Dict[str, Any],
    force_refresh: bool = False,
    db: str | Path = DB,
) -> Dict[str, Any]:
    if run_step1_2 is None:
        raise RuntimeError("backend.step1_2_engine.run_step1_2 is unavailable")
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
    rain = float((weather or {}).get("forecast_rain_mm") or 0.0)
    total = max(len(candidates), 1)

    est_yields = []
    for c in candidates:
        y = float(c.get("xgb_predicted_t_ha") or 0.0)
        if y <= 0.0:
            yr = c.get("yield_range_quintals")
            exp_q = float((yr or {}).get("expected") if isinstance(yr, dict) else (c.get("expected_quintals") or 0.0))
            if exp_q > 0.0:
                y = exp_q / (HA_TO_ACRE * 10.0)
        est_yields.append(y)
    max_y = max(est_yields) if any(y > 0 for y in est_yields) else 1.0

    out = []
    for idx, c in enumerate(candidates):
        row = dict(c)
        if float(row.get("xgb_predicted_t_ha") or 0.0) <= 0.0 and est_yields[idx] > 0.0:
            row["xgb_predicted_t_ha"] = round(est_yields[idx], 3)

        raw_fit = row.get("fit_score")
        if raw_fit is None:
            for k in ("agronomic_fit", "suitability_score", "fit", "fit_pct", "overall_score_pct"):
                if row.get(k) is not None:
                    v = float(row[k])
                    raw_fit = v / 100.0 if v > 1.0 else v
                    break

        if raw_fit is None or float(raw_fit) <= 0.0:
            y_norm = max(0.0, min(1.0, est_yields[idx] / max_y))
            perish = str(row.get("perishability") or "").lower()
            rain_adj = -0.08 if (rain > 120 and perish in {"high", "very_high"}) else 0.0
            sat_pct = float(row.get("saturation_pct") or 0.0)
            sat_adj = -min(0.08, max(0.0, sat_pct / 100.0) * 0.08)
            rank_tie = ((total - idx) / total) * 0.06
            raw_fit = round(max(0.20, min(0.95, 0.42 + 0.42 * y_norm + rain_adj + sat_adj + rank_tie)), 3)

        row["fit_score"] = round(float(max(0.0, min(1.0, float(raw_fit)))), 3)
        out.append(row)
    return out


def _cache_key(plot_input, force_refresh, top_n, use_live_supabase, db):
    payload = json.dumps(plot_input or {}, sort_keys=True, default=str)
    return (payload, bool(force_refresh), int(top_n), bool(use_live_supabase), str(db))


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
    constraints = step1_2.get("constraints") or {}
    region = step1_2.get("region") or plot_input.get("region") or "Davangere"
    state = step1_2.get("state") or resolve_state_for_region(region)
    area_acres = float(
        step1_2.get("area_acres")
        if step1_2.get("area_acres") is not None
        else constraints.get("area_acres") or plot_input.get("area_acres") or 1.0
    )
    budget_inr = float(
        step1_2.get("budget_inr")
        if step1_2.get("budget_inr") is not None
        else constraints.get("budget_inr") or plot_input.get("budget_inr") or 0.0
    )
    weather = step1_2.get("ground_signals") or step1_2.get("weather_climate") or {}
    raw_cands = step1_2.get("candidates") or step1_2.get("ranked_crops") or step1_2.get("crops") or []

    profiles_by_name = {
        str(prof.get("crop_name") or prof.get("name") or "").strip().lower(): prof
        for prof in _load_crop_profiles()
    }
    enriched_cands = []
    for c in raw_cands:
        row = dict(c)
        cname_key = str(row.get("crop_name") or row.get("name") or "").strip().lower()
        prof = profiles_by_name.get(cname_key) or {}

        cost_val = float(row.get("estimated_cost_inr") or 0.0)
        if cost_val <= 0.0:
            cpa = float(prof.get("cost_per_acre_inr") or prof.get("input_cost_per_acre") or 12000.0)
            cost_val = round(cpa * area_acres, 2)
        row["estimated_cost_inr"] = cost_val

        yr = row.get("yield_range_quintals")
        if not isinstance(yr, dict) or yr.get("expected") is None:
            base_q_pa = float(prof.get("base_yield_quintals_per_acre") or 18.0)
            exp_q = round(base_q_pa * area_acres, 1)
            row["yield_range_quintals"] = {
                "low": round(exp_q * 0.85, 1),
                "expected": exp_q,
                "high": round(exp_q * 1.15, 1),
            }
            row.setdefault("expected_quintals", exp_q)

        price_q = float(
            row.get("live_price_per_quintal_inr")
            or row.get("price_per_quintal_inr")
            or prof.get("price_per_quintal_inr")
            or 0.0
        )
        exp_q_val = float((row.get("yield_range_quintals") or {}).get("expected") or 0.0)
        if price_q > 0.0 and exp_q_val > 0.0:
            rev = round(price_q * exp_q_val, 2)
            row.setdefault("expected_revenue_inr", rev)
            if row.get("expected_net_profit_inr") is None:
                row["expected_net_profit_inr"] = round(rev - cost_val, 2)

        enriched_cands.append(row)

    candidates_with_fit = _ensure_candidate_fit_scores(enriched_cands, weather=weather)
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
    src_by_name = {
        str(c.get("crop_name") or "").strip().lower(): c
        for c in candidates_with_fit
        if c.get("crop_name")
    }
    merged_ranked = []
    for row in ranked_all or []:
        r = dict(row)
        orig = src_by_name.get(str(r.get("crop_name") or "").strip().lower()) or {}
        for k in (
            "estimated_cost_inr",
            "expected_net_profit_inr",
            "expected_revenue_inr",
            "yield_range_quintals",
            "yield_range",
            "price_per_quintal_inr",
            "live_price_per_quintal_inr",
            "xgb_predicted_t_ha",
        ):
            val = r.get(k)
            if val is None or (k == "estimated_cost_inr" and float(val or 0) == 0.0 and orig.get(k)):
                if orig.get(k) is not None:
                    r[k] = orig[k]
        r_fit = r.get("fit_score")
        o_fit = orig.get("fit_score")
        if r_fit is None or (float(r_fit) == 0.45 and o_fit is not None and float(o_fit) != 0.45):
            if o_fit is not None:
                r["fit_score"] = round(float(o_fit), 3)
        merged_ranked.append(r)
    ranked_all = merged_ranked
    ranked = ranked_all[:top_n] if top_n else ranked_all

    discovered_count = step1_2.get("step1_discovered_count")
    if discovered_count is None:
        discovered_count = len(raw_cands)

    result = {
        **step1_2,
        "step1_discovered_count": discovered_count,
        "all_ranked_crops": ranked_all,
        "ranked_crops": ranked,
        "step3_ranked_crops": ranked,
    }
    _ANALYZE_CACHE[key] = (time.monotonic(), result)
    return result


def approve_crop(
    crop_name: str | None = None,
    plot_id: str = "",
    region: str = "",
    area_acres: float = 0.0,
    season: str = "Rabi",
    state: str = "Karnataka",
    approved_by: str | None = None,
    db: str | Path = DB,
    crop_id: str | None = None,
    sync_supabase: bool = False,
) -> Dict[str, Any]:
    """Commit an approved crop allocation to the regional ledger and clear cache."""
    crop_name = crop_name or crop_id or ""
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
        if "approved_by" in params and approved_by:
            kwargs["approved_by"] = approved_by
        if "sync_supabase" in params:
            kwargs["sync_supabase"] = sync_supabase
        if "db" in params:
            kwargs["db"] = db
        try:
            res = fn(crop_name, plot_id, region, acres, **kwargs)
            if isinstance(res, dict):
                res.setdefault("committed_acres", acres)
                res.setdefault("area_acres", acres)
                return res
            return {
                "crop_name": crop_name,
                "plot_id": plot_id,
                "region": region,
                "committed_acres": acres,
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
    extra_acres: tuple[float, ...] | list[float] | None = None,
    use_live_supabase: bool = True,
    db: str | Path | None = None,
) -> Dict[str, Any]:
    """Run regional oversupply stress scenarios for a crop."""
    if extra_acres is not None and not extra_acres_list:
        extra_acres_list = list(extra_acres)

    ledger_db = db or DB
    region = str((analysis or {}).get("region") or "Davangere")
    constraints = (analysis or {}).get("constraints") or {}
    area_acres = float(constraints.get("area_acres") or (analysis or {}).get("area_acres") or 1.0)

    candidates = (
        (analysis or {}).get("all_ranked_crops")
        or (analysis or {}).get("step3_ranked_crops")
        or (analysis or {}).get("ranked_crops")
        or (analysis or {}).get("candidates")
        or []
    )
    target = next(
        (c for c in candidates if str(c.get("crop_name", "")).lower() == str(crop_name).lower()),
        {"crop_name": crop_name},
    )

    sim_sig = inspect.signature(simulate_oversupply_scenarios)
    sim_kwargs: Dict[str, Any] = {}
    if "region" in sim_sig.parameters:
        sim_kwargs["region"] = region
    if "area_acres" in sim_sig.parameters:
        sim_kwargs["area_acres"] = area_acres
    if "db" in sim_sig.parameters:
        sim_kwargs["db"] = ledger_db
    if "extra_acres_list" in sim_sig.parameters and extra_acres_list:
        sim_kwargs["extra_acres_list"] = extra_acres_list

    sim = simulate_oversupply_scenarios(target, **sim_kwargs)
    if not isinstance(sim, dict):
        sim = {"crop_name": crop_name, "scenarios": list(sim or [])}
    sim.setdefault("crop_name", crop_name)

    if extra_acres_list:
        sat_info = get_crop_saturation(region, target.get("crop_name", crop_name), db=ledger_db)
        base_planted = float((sat_info or {}).get("planted") or 0.0)
        cap = max(float((sat_info or {}).get("capacity") or 1000.0), 1.0)
        cost = float(target.get("estimated_cost_inr") or 30000.0)
        yr = target.get("yield_range_quintals") or {}
        exp_q = max(float(yr.get("expected") or target.get("expected_quintals") or 40.0), 1.0)
        base_price = float(
            target.get("live_price_per_quintal_inr")
            or target.get("price_per_quintal_inr")
            or 2400.0
        )
        scenarios = []
        for extra in extra_acres_list:
            sat_pct = round(((base_planted + float(extra)) / cap) * 100.0, 1)
            mult = max(0.45, 1.0 - max(0.0, (sat_pct - 40.0) * 0.0045))
            proj_price = round(base_price * mult, 1)
            profit = round((proj_price * exp_q) - cost, 1)
            scenarios.append({
                "extra_acres": extra,
                "regional_saturation_pct": sat_pct,
                "projected_price_inr_q": proj_price,
                "profit": profit,
            })
        sim["scenarios"] = scenarios

    return sim


def analyze_crop_rotation(
    crop_history: List[str],
    soil_profile: Optional[Dict[str, Any]] = None,
    current_season: str = "Rabi",
) -> Dict[str, Any]:
    """Build a conservative, catalogue-wide crop rotation plan."""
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

    history = [str(name).strip() for name in (crop_history or []) if str(name).strip()]
    history_keys = [canonical(name) for name in history]

    def crop_group(name: str) -> str:
        item = next((c for c in unique_crops if c["identity"] == canonical(name)), None)
        return item["category"] if item else "Unknown"

    history_groups = [crop_group(name) for name in history]

    def is_pulse(group: str) -> bool:
        return "pulse" in group.lower() or "legume" in group.lower()

    season_order = ["Rabi", "Summer", "Kharif"]
    season = next((s for s in season_order if s.lower() == str(current_season).lower()), "Rabi")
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
                reasons.append("Pulse-group option; may support diversification when locally suitable.")

            if not reasons:
                reasons.append("Catalogue option; check local suitability.")

            scored.append({
                "crop_name": crop["crop_name"],
                "category": group,
                "score": round(score, 2),
                "reasons": reasons,
                "confidence": "Group-level only",
            })

        scored.sort(key=lambda item: (-item["score"], item["crop_name"].casefold()))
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
            name for name in history if history_keys.count(canonical(name)) > 1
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
