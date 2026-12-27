from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from backend.step1_2_engine import run_step1_2, score_crops_step2
from backend.step3_ledger import DB, on_approve, rank_crops, simulate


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
            if not commodity or price is None:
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

    step1 = run_step1_2(plot_input)
    mandi_prices = dict(step1.get("mandi_prices") or {})
    used_cache_fallback = False

    if not mandi_prices and use_live_supabase:
        loc = step1.get("location") or {}
        state = str(loc.get("state") or step1.get("state") or "Karnataka")
        cached = _load_mandi_cache_fallback(state)
        if cached:
            mandi_prices = cached
            step1 = {**step1, "mandi_prices": mandi_prices}
            used_cache_fallback = True

    if use_live_supabase and not used_cache_fallback:
        _persist_step1_telemetry(place_query, step1)

    ranked_crops = list(step1.get("ranked_crops") or [])
    if not ranked_crops or used_cache_fallback:
        area_acres = float(plot_input.get("area_acres") or 1.0)
        ranked_crops = score_crops_step2(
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

    step2_payload = {
        **step1,
        "mandi_prices": mandi_prices,
        "ranked_crops": ranked_crops,
        "crops": ranked_crops,
    }

    try:
        step3_ranked = rank_crops(
            step2_payload,
            db=db,
            top_n=top_n,
            use_live_supabase=use_live_supabase,
        )
    except TypeError:
        step3_ranked = rank_crops(step2_payload, db=db, top_n=top_n)

    step3_by_key = {
        str(row.get("canonical_key") or row.get("crop_name") or "").lower(): row
        for row in step3_ranked
    }

    enriched_crops: list[Dict[str, Any]] = []
    for item in ranked_crops:
        key = str(item.get("canonical_key") or item.get("crop_name") or "").lower()
        merged = dict(item)
        if key in step3_by_key:
            merged["step3"] = step3_by_key[key]
        enriched_crops.append(merged)

    counts = {
        "actionable": sum(1 for c in ranked_crops if c.get("decision_tier") == "actionable"),
        "needs_calibration": sum(
            1 for c in ranked_crops if c.get("decision_tier") == "needs_calibration"
        ),
        "no_live_quote": sum(
            1 for c in ranked_crops if c.get("decision_tier") == "no_live_quote"
        ),
    }

    top_slice = enriched_crops[:top_n] if top_n else enriched_crops

    return {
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
        "total_crops_evaluated": len(ranked_crops),
        "counts": counts,
        "ranked_crops": top_slice,
        "all_ranked_crops": enriched_crops,
        "step3_ranked_crops": step3_ranked,
        "step2_payload": step2_payload,
    }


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