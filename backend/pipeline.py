from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional

from backend.step1_2_engine import run_step1_2, score_crops_step2
from backend.step3_ledger import DB, on_approve, rank_crops, simulate

_NON_CROP_TERMS = {
    "ox",
    "bull",
    "cattle",
    "cow",
    "buffalo",
    "goat",
    "sheep",
    "poultry",
    "chicken",
    "hen",
    "pig",
    "swine",
    "camel",
    "horse",
    "mule",
    "donkey",
    "milk",
    "egg",
    "eggs",
    "wool",
    "hide",
    "hides",
    "fish",
    "livestock",
}

_ANALYSIS_CACHE: dict[str, tuple[float, Dict[str, Any]]] = {}
_ANALYSIS_TTL_S = 900.0
_ANALYSIS_MAX_ENTRIES = 128


def _is_valid_crop_name(name: str | None) -> bool:
    cleaned = re.sub(r"\s+", " ", (name or "").strip().lower())
    if not cleaned:
        return False
    tokens = set(re.findall(r"[a-z]+", cleaned))
    if cleaned in _NON_CROP_TERMS or (tokens & _NON_CROP_TERMS):
        return False
    return True


def _norm_key(val: str | None) -> str:
    return "".join(ch for ch in (val or "").strip().lower() if ch.isalnum())


def _extract_fit_pct(row: Dict[str, Any]) -> float:
    for key in ("fit_score", "agronomic_fit", "suitability_score", "fit"):
        val = row.get(key)
        if val is not None:
            fval = float(val)
            if fval > 0.0:
                return round(fval * 100.0 if fval <= 1.0 else min(100.0, fval), 1)
    for key in ("overall_score_pct", "fit_score_pct", "suitability_pct", "fit_pct"):
        val = row.get(key)
        if val is not None:
            fval = float(val)
            if fval > 0.0:
                return round(min(100.0, fval), 1)
    return 0.0


def _scrub_stale_zero_fit_text(text: str | None, fit_pct: float) -> str:
    txt = str(text or "")
    if fit_pct > 0.0 and "fit=0%" in txt:
        return re.sub(r"fit=0(?:\.0)?%", f"fit={fit_pct:.0f}%", txt)
    return txt


def _persist_step1_telemetry(place_query: str, step1: Dict[str, Any]) -> None:
    """Best-effort Step 1 persistence; never blocks scoring or ledger reads."""
    mandi_prices = step1.get("mandi_prices") or {}
    if not mandi_prices:
        return

    try:
        from backend.supabase_store import (
            get_supabase_client,
            log_step1_run,
            register_discovered_crops,
            upsert_mandi_cache,
        )

        sb = get_supabase_client()
        if sb is None:
            return

        loc = step1.get("location") or {}
        state = str(loc.get("state") or step1.get("state") or "Karnataka")

        try:
            register_discovered_crops(sb, mandi_prices)
        except Exception:
            pass
        try:
            upsert_mandi_cache(sb, state, mandi_prices)
        except Exception:
            pass
        try:
            log_step1_run(sb, place_query, step1)
        except Exception:
            pass
    except Exception:
        return


def _load_mandi_cache_fallback(state: str) -> Dict[str, Dict[str, Any]]:
    """Load cached mandi rows from mandi_price_cache when live APMC is empty."""
    try:
        from backend.supabase_store import get_supabase_client

        sb = get_supabase_client()
        if sb is None:
            return {}

        resp = (
            sb.table("mandi_price_cache")
            .select("commodity,market,arrival_date,modal_price_inr,source_status")
            .eq("state", state)
            .execute()
        )
        rows = resp.data or []
        cached: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            commodity = str(row.get("commodity") or "").strip()
            price = row.get("modal_price_inr")
            if not commodity or price is None or not _is_valid_crop_name(commodity):
                continue
            cached[commodity] = {
                "modal_price_inr": float(price),
                "market": row.get("market") or f"{state} Cache",
                "arrival_date": row.get("arrival_date"),
                "status": "cached_fallback",
            }
        return cached
    except Exception:
        return {}


def _enrich_crops_with_real_yield_and_economics(
    crops: list[Dict[str, Any]],
    state_name: str,
    district_name: str,
    season: str,
    area_acres: float,
    cost_per_acre_default: float = 12000.0,
) -> list[Dict[str, Any]]:
    try:
        from backend.real_yield_model import predict_yield_t_ha
    except Exception:
        predict_yield_t_ha = None

    safe_area = max(float(area_acres or 1.0), 0.1)
    enriched: list[Dict[str, Any]] = []

    for item in crops:
        crop_name = str(item.get("crop_name") or "").strip()
        if not _is_valid_crop_name(crop_name):
            continue

        row = dict(item)
        fit_pct = _extract_fit_pct(row)
        row["overall_score_pct"] = fit_pct
        row["fit_score"] = round(fit_pct / 100.0, 4)

        exp_q = row.get("expected_quintals")
        if exp_q is None and predict_yield_t_ha is not None:
            try:
                t_ha = predict_yield_t_ha(state_name, district_name, crop_name, season)
                if t_ha is not None and float(t_ha) > 0:
                    q_per_acre = (float(t_ha) * 10.0) / 2.47105
                    exp_q = round(q_per_acre * safe_area, 1)
                    row["expected_quintals"] = exp_q
                    row["yield_source"] = "xgboost_real_yield_v1"
            except Exception:
                pass

        yr = row.get("yield_range_quintals")
        if not isinstance(yr, dict) or yr.get("expected") is None:
            if exp_q is not None:
                val = float(exp_q)
                row["yield_range_quintals"] = {
                    "low": round(val * 0.8, 1),
                    "expected": round(val, 1),
                    "high": round(val * 1.2, 1),
                }

        est_cost = row.get("estimated_cost_inr")
        if est_cost is None or float(est_cost) <= 0:
            be = row.get("break_even_per_quintal_inr")
            if be is not None and exp_q is not None and float(be) > 0:
                est_cost = round(float(be) * float(exp_q), 0)
            else:
                est_cost = round(cost_per_acre_default * safe_area, 0)
        row["estimated_cost_inr"] = float(est_cost)

        if row.get("expected_return_or_profit") is None:
            price = row.get("live_price_per_quintal_inr")
            if price is not None and exp_q is not None:
                gross = float(price) * float(exp_q)
                row["expected_return_or_profit"] = round(gross - float(est_cost))

        enriched.append(row)

    return enriched


def _prune_analysis_cache(now: float) -> None:
    expired = [k for k, (ts, _) in _ANALYSIS_CACHE.items() if (now - ts) >= _ANALYSIS_TTL_S]
    for k in expired:
        _ANALYSIS_CACHE.pop(k, None)
    if len(_ANALYSIS_CACHE) >= _ANALYSIS_MAX_ENTRIES:
        oldest = sorted(_ANALYSIS_CACHE.items(), key=lambda kv: kv[1][0])
        for k, _ in oldest[: len(_ANALYSIS_CACHE) - _ANALYSIS_MAX_ENTRIES + 1]:
            _ANALYSIS_CACHE.pop(k, None)


def analyze_plot(
    plot_input: Dict[str, Any],
    db: str | Path = DB,
    top_n: int = 5,
    use_live_supabase: bool = True,
) -> Dict[str, Any]:
    """Run live Step 1-2 discovery/scoring, cache fallback/telemetry, and Step 3 rankings."""
    place_query = str(
        plot_input.get("place_name")
        or plot_input.get("region")
        or "Bengaluru Rural"
    )

    sync_sb = use_live_supabase and os.getenv("AGROTRACE_SYNC_SUPABASE") == "1"
    soil = plot_input.get("soil_profile") or {}
    cache_key = repr((
        plot_input.get("plot_id"),
        place_query,
        plot_input.get("lat"),
        plot_input.get("lon"),
        plot_input.get("season"),
        plot_input.get("water_availability"),
        round(float(plot_input.get("area_acres") or 0), 2),
        round(float(plot_input.get("budget_inr") or 0), 0),
        soil.get("ph", plot_input.get("soil_ph")),
        top_n,
        sync_sb,
    ))
    now = time.monotonic()
    cached_entry = _ANALYSIS_CACHE.get(cache_key)
    if cached_entry and (now - cached_entry[0]) < _ANALYSIS_TTL_S:
        return cached_entry[1]

    step1 = run_step1_2(plot_input)
    raw_mandi = dict(step1.get("mandi_prices") or {})
    mandi_prices = {k: v for k, v in raw_mandi.items() if _is_valid_crop_name(k)}
    used_cache_fallback = False

    if not mandi_prices and sync_sb:
        loc = step1.get("location") or {}
        state = str(loc.get("state") or step1.get("state") or "Karnataka")
        cached = _load_mandi_cache_fallback(state)
        if cached:
            mandi_prices = cached
            used_cache_fallback = True

    step1 = {**step1, "mandi_prices": mandi_prices}

    if sync_sb and not used_cache_fallback:
        _persist_step1_telemetry(place_query, step1)

    ranked_crops = [
        c for c in list(step1.get("ranked_crops") or [])
        if _is_valid_crop_name(c.get("crop_name"))
    ]
    area_acres = float(plot_input.get("area_acres") or 1.0)

    if not ranked_crops or used_cache_fallback:
        scored = score_crops_step2(
            step1_payload={
                "plot_id": step1.get("plot_id"),
                "region": step1.get("region"),
                "location": {
                    "region_code": step1.get("region_code"),
                    "district": step1.get("region"),
                    "state": (step1.get("location") or {}).get("state"),
                },
                "coordinates": step1.get("coordinates") or {},
                "soil": step1.get("soil_profile") or {},
                "weather": step1.get("weather_climate") or {},
                "mandi_prices": mandi_prices,
            },
            area_acres=area_acres,
        )
        ranked_crops = [c for c in scored if _is_valid_crop_name(c.get("crop_name"))]

    loc_meta = step1.get("location") or {}
    ranked_crops = _enrich_crops_with_real_yield_and_economics(
        ranked_crops,
        state_name=str(loc_meta.get("state") or plot_input.get("state") or "Karnataka"),
        district_name=str(loc_meta.get("district") or step1.get("region") or place_query),
        season=str(plot_input.get("season") or ""),
        area_acres=area_acres,
    )

    step2_payload = {
        **step1,
        "mandi_prices": mandi_prices,
        "ranked_crops": ranked_crops,
        "crops": ranked_crops,
    }

    try:
        step3_raw = rank_crops(
            step2_payload,
            db=db,
            top_n=top_n,
            use_live_supabase=sync_sb,
        )
    except TypeError:
        step3_raw = rank_crops(step2_payload, db=db, top_n=top_n)

    step2_by_key = {_norm_key(row.get("crop_name")): row for row in ranked_crops}
    step3_ranked: list[Dict[str, Any]] = []
    for idx, row in enumerate(step3_raw or [], start=1):
        if not _is_valid_crop_name(row.get("crop_name")):
            continue
        item = dict(row)
        item["rank"] = idx
        key = _norm_key(item.get("crop_name"))
        base = step2_by_key.get(key) or {}
        fit_pct = _extract_fit_pct(item) or _extract_fit_pct(base)
        if fit_pct > 0.0:
            item["overall_score_pct"] = fit_pct
            item["fit_score"] = round(fit_pct / 100.0, 4)
        if item.get("why_ranked"):
            item["why_ranked"] = _scrub_stale_zero_fit_text(item["why_ranked"], fit_pct)
        step3_ranked.append(item)

    step3_by_key = {_norm_key(row.get("crop_name")): row for row in step3_ranked}

    enriched_crops: list[Dict[str, Any]] = []
    for item in ranked_crops:
        key = _norm_key(item.get("crop_name"))
        merged = dict(item)
        if key in step3_by_key:
            s3 = step3_by_key[key]
            merged["step3"] = s3
            for k in (
                "rank",
                "score",
                "expected_return_or_profit",
                "saturation_status",
                "saturation_pct",
                "why_ranked",
            ):
                if s3.get(k) is not None:
                    merged[k] = s3[k]
            s3_fit = _extract_fit_pct(s3)
            effective_fit = s3_fit if s3_fit > 0.0 else _extract_fit_pct(merged)
            if effective_fit > 0.0:
                merged["overall_score_pct"] = effective_fit
                merged["fit_score"] = round(effective_fit / 100.0, 4)
            if merged.get("why_ranked"):
                merged["why_ranked"] = _scrub_stale_zero_fit_text(merged["why_ranked"], effective_fit)
        enriched_crops.append(merged)

    counts = {
        "actionable": sum(1 for c in enriched_crops if c.get("decision_tier") == "actionable"),
        "needs_calibration": sum(
            1 for c in enriched_crops if c.get("decision_tier") == "needs_calibration"
        ),
        "no_live_quote": sum(
            1 for c in enriched_crops if c.get("decision_tier") == "no_live_quote"
        ),
    }

    top_slice = enriched_crops[:top_n] if top_n else enriched_crops

    result = {
        "plot_id": step1.get("plot_id"),
        "region": step1.get("region"),
        "region_code": step1.get("region_code"),
        "constraints": step1.get("constraints") or {},
        "coordinates": step1.get("coordinates") or {},
        "soil_profile": step1.get("soil_profile") or {},
        "weather_climate": step1.get("weather_climate") or {},
        "mandi_prices": mandi_prices,
        "used_cache_fallback": used_cache_fallback,
        "step1_discovered_count": len(mandi_prices),
        "total_crops_evaluated": len(enriched_crops),
        "counts": counts,
        "ranked_crops": top_slice,
        "all_ranked_crops": enriched_crops,
        "step3_ranked_crops": step3_ranked,
        "step2_payload": step2_payload,
    }
    _prune_analysis_cache(now)
    _ANALYSIS_CACHE[cache_key] = (now, result)
    return result


def simulate_crop(
    analysis_or_step2: Dict[str, Any],
    crop_name: str,
    extra_acres: tuple[float, ...] = (0, 100, 200, 400),
    db: str | Path = DB,
    use_live_supabase: bool = True,
) -> Dict[str, Any]:
    """Run Step 3 saturation & profit simulation from an analyze_plot or Step 2 payload."""
    step2 = analysis_or_step2.get("step2_payload") or analysis_or_step2
    return simulate(
        step2=step2,
        crop_name=crop_name,
        extra_acres=extra_acres,
        db=db,
        use_live_supabase=use_live_supabase,
    )


def approve_crop(
    crop_id: str,
    plot_id: str,
    region: str,
    area_acres: float,
    sync_supabase: bool = False,
    db: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Idempotently commit planting acres to SQLite and optionally Supabase RPC."""
    return on_approve(
        crop_id=crop_id,
        plot_id=plot_id,
        region=region,
        area_acres=area_acres,
        db=db if db is not None else DB,
        sync_supabase=sync_supabase,
    )