"""Crop-agnostic Step 1-2 scoring engine for AgroTraceAi."""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any, Dict, List, Optional, Tuple


def _norm(value: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").strip().lower())


def _canonical_crop_key(value: Optional[str]) -> str:
    """Strips parenthetical APMC qualifiers so Paddy(Common) and Paddy align."""
    cleaned = re.sub(r"\([^)]*\)", " ", (value or "").strip().lower())
    cleaned = cleaned.split("/", 1)[0]
    key = re.sub(r"[^a-z0-9]+", "", cleaned)
    return key or _norm(value)


def _clamp(val: float, low: float = 0.0, high: float = 100.0) -> float:
    return round(min(high, max(low, val)), 1)


def _parse_arrival_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    text = str(raw).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _compute_age_days(arrival_date_str: Optional[str]) -> Optional[int]:
    parsed = _parse_arrival_date(arrival_date_str)
    if parsed is None:
        return None
    return max(0, (date.today() - parsed).days)


def _envelope_score(
    value: Optional[float],
    low: Optional[float],
    high: Optional[float],
    span: float,
) -> Optional[float]:
    if value is None or low is None or high is None:
        return None
    if low <= value <= high:
        return 100.0
    distance = (low - value) if value < low else (value - high)
    return _clamp(100.0 - (distance / max(span, 1e-6)) * 100.0)


def _saturation_multiplier(saturation_pct: Optional[float]) -> float:
    if saturation_pct is None:
        return 1.0
    if saturation_pct >= 90.0:
        return 0.50
    if saturation_pct >= 70.0:
        return 0.80
    return 1.00


def _classify_locality(market: Optional[str], district: Optional[str]) -> Tuple[str, bool]:
    if not market:
        return "unknown", False
    m_key = _norm(market)
    d_key = _norm(district)
    if d_key and d_key in m_key:
        return "local_district", True
    return "regional_or_mirror", False


def _pick_better_price_entry(
    current: Optional[Tuple[str, Dict[str, Any]]],
    candidate_label: str,
    candidate_meta: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    if current is None:
        return candidate_label, candidate_meta

    cur_label, cur_meta = current
    cur_price = cur_meta.get("modal_price_inr")
    cand_price = candidate_meta.get("modal_price_inr")

    if cur_price is None and cand_price is not None:
        return candidate_label, candidate_meta
    if cur_price is not None and cand_price is None:
        return cur_label, cur_meta

    cur_date = _parse_arrival_date(cur_meta.get("arrival_date"))
    cand_date = _parse_arrival_date(candidate_meta.get("arrival_date"))
    if cand_date is not None and (cur_date is None or cand_date > cur_date):
        return candidate_label, candidate_meta

    return cur_label, cur_meta


def _index_catalog(catalog_rows: Optional[List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for row in catalog_rows or []:
        if not isinstance(row, dict):
            continue
        for field in ("crop_name", "commodity_agmarknet"):
            key = _canonical_crop_key(row.get(field))
            if not key:
                continue
            existing = indexed.get(key)
            if existing is None:
                indexed[key] = row
            else:
                existing_score = int(existing.get("yield_q_per_acre") is not None) + int(
                    existing.get("break_even_per_quintal_inr") is not None
                )
                cand_score = int(row.get("yield_q_per_acre") is not None) + int(
                    row.get("break_even_per_quintal_inr") is not None
                )
                if cand_score > existing_score:
                    indexed[key] = row
    return indexed


def _index_snapshots(
    ledger_snapshots: Optional[Dict[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for name, snap in (ledger_snapshots or {}).items():
        key = _canonical_crop_key(name)
        if key and isinstance(snap, dict) and key not in indexed:
            indexed[key] = snap
    return indexed


def _index_prices(
    step1_payload: Dict[str, Any],
    live_prices_inr_per_q: Optional[Dict[str, float]],
) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    indexed: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    mandi_prices = step1_payload.get("mandi_prices") or {}

    for commodity, entry in mandi_prices.items():
        key = _canonical_crop_key(commodity)
        if not key:
            continue
        payload = dict(entry) if isinstance(entry, dict) else {"modal_price_inr": entry}
        indexed[key] = _pick_better_price_entry(indexed.get(key), commodity, payload)

    for commodity, price in (live_prices_inr_per_q or {}).items():
        key = _canonical_crop_key(commodity)
        if not key or price is None:
            continue
        label, existing = indexed.get(key, (commodity, {}))
        updated = dict(existing)
        updated["modal_price_inr"] = float(price)
        updated.setdefault("status", "override")
        indexed[key] = _pick_better_price_entry(indexed.get(key), label, updated)

    return indexed


def score_crops_step2(
    step1_payload: Dict[str, Any],
    area_acres: float,
    ledger_snapshots: Optional[Dict[str, Dict[str, Any]]] = None,
    live_prices_inr_per_q: Optional[Dict[str, float]] = None,
    catalog_rows: Optional[List[Dict[str, Any]]] = None,
    crop_profiles: Optional[Dict[str, Dict[str, Any]]] = None,
    include_unpriced_catalog: bool = True,
) -> List[Dict[str, Any]]:
    """
    Crop-agnostic Step 2 scorer with canonical deduplication, locality/freshness
    metadata, and explicit separation between actionable and unpriced rows.
    """
    location = step1_payload.get("location") or {}
    region_code = location.get("region_code")
    district = location.get("district")
    weather = step1_payload.get("weather") or {}
    soil = step1_payload.get("soil") or {}

    moisture_pct = (
        soil.get("soil_moisture_pct")
        if soil.get("soil_moisture_pct") is not None
        else soil.get("moisture_pct")
        if soil.get("moisture_pct") is not None
        else weather.get("soil_moisture_pct")
    )
    soil_ph = soil.get("soil_ph") if soil.get("soil_ph") is not None else soil.get("ph")
    temp_c = weather.get("temp_c") if weather.get("temp_c") is not None else weather.get("avg_temp_c")

    prices_by_key = _index_prices(step1_payload, live_prices_inr_per_q)
    catalog_by_key = _index_catalog(catalog_rows)
    snaps_by_key = _index_snapshots(ledger_snapshots)
    profiles_by_key = {
        _canonical_crop_key(k): v
        for k, v in (crop_profiles or {}).items()
        if _canonical_crop_key(k)
    }

    live_keys = list(prices_by_key.keys())
    extra_keys = [
        k
        for k in dict.fromkeys(
            list(catalog_by_key.keys()) + list(profiles_by_key.keys()) + list(snaps_by_key.keys())
        )
        if k not in prices_by_key
    ]
    all_keys = live_keys + (extra_keys if include_unpriced_catalog else [])

    safe_area = max(0.1, float(area_acres))
    ranked: List[Dict[str, Any]] = []

    for key in all_keys:
        price_label, price_meta = prices_by_key.get(key, (None, {}))
        cat_row = catalog_by_key.get(key) or {}
        prof = profiles_by_key.get(key) or {}
        snap = snaps_by_key.get(key) or {}

        crop_name = price_label or cat_row.get("crop_name") or key

        raw_price = price_meta.get("modal_price_inr")
        live_price = float(raw_price) if raw_price is not None else None
        has_live_price = live_price is not None

        yield_q_per_acre = cat_row.get("yield_q_per_acre", prof.get("yield_q_per_acre"))
        break_even = cat_row.get(
            "break_even_per_quintal_inr",
            prof.get("break_even_per_quintal_inr"),
        )

        ph_min = cat_row.get("ph_min", prof.get("ph_min"))
        ph_max = cat_row.get("ph_max", prof.get("ph_max"))
        m_min = cat_row.get("moisture_min", prof.get("moisture_min"))
        m_max = cat_row.get("moisture_max", prof.get("moisture_max"))

        sat_pct = snap.get("saturation_pct")
        sat_val = float(sat_pct) if sat_pct is not None else None
        is_ledger_calibrated = sat_val is not None
        chan_sat = snap.get("channel_saturation_pct")
        chan_score = snap.get("channel_availability_score")

        missing: List[str] = []
        if not has_live_price:
            missing.append("mandi_price")
        if yield_q_per_acre is None:
            missing.append("yield_q_per_acre")
        if break_even is None:
            missing.append("break_even_per_quintal_inr")
        if not is_ledger_calibrated:
            missing.append("saturation_pct")

        ph_score = _envelope_score(
            float(soil_ph) if soil_ph is not None else None,
            float(ph_min) if ph_min is not None else None,
            float(ph_max) if ph_max is not None else None,
            span=2.0,
        )
        moist_score = _envelope_score(
            float(moisture_pct) if moisture_pct is not None else None,
            float(m_min) if m_min is not None else None,
            float(m_max) if m_max is not None else None,
            span=25.0,
        )
        agro_parts = [s for s in (ph_score, moist_score) if s is not None]
        agro_score = round(sum(agro_parts) / len(agro_parts), 1) if agro_parts else None

        profit_score: Optional[float] = None
        if has_live_price and break_even is not None and float(break_even) > 0:
            margin_pct = ((live_price - float(break_even)) / float(break_even)) * 100.0
            profit_score = _clamp(margin_pct)

        if chan_score is not None:
            chain_score: Optional[float] = _clamp(float(chan_score))
        elif chan_sat is not None:
            chain_score = _clamp(100.0 - float(chan_sat))
        else:
            chain_score = None

        weighted_components = [
            (0.45, agro_score),
            (0.35, profit_score),
            (0.20, chain_score),
        ]
        present = [(w, v) for w, v in weighted_components if v is not None]
        mult = _saturation_multiplier(sat_val)

        if not has_live_price:
            raw_weighted = None
            overall_score = None
            decision_tier = "no_live_quote"
        elif present:
            raw_weighted = sum(w * v for w, v in present) / sum(w for w, _ in present)
            overall_score = round(raw_weighted * mult, 1)
            decision_tier = (
                "actionable"
                if (yield_q_per_acre is not None and break_even is not None and is_ledger_calibrated)
                else "needs_calibration"
            )
        else:
            raw_weighted = None
            overall_score = None
            decision_tier = "needs_calibration"

        expected_quintals = (
            round(float(yield_q_per_acre) * safe_area, 1)
            if yield_q_per_acre is not None
            else None
        )

        market_name = price_meta.get("market")
        locality, is_local = _classify_locality(market_name, district)
        arrival_date = price_meta.get("arrival_date")

        ranked.append(
            {
                "crop_name": crop_name,
                "canonical_key": key,
                "category": cat_row.get("category") or prof.get("category") or "unclassified",
                "region_code": region_code,
                "has_live_price": has_live_price,
                "is_ledger_calibrated": is_ledger_calibrated,
                "decision_tier": decision_tier,
                "overall_score_pct": overall_score,
                "raw_weighted_pct": round(raw_weighted, 1) if raw_weighted is not None else None,
                "saturation_pct": sat_val,
                "saturation_multiplier": mult,
                "expected_quintals": expected_quintals,
                "break_even_per_quintal_inr": float(break_even) if break_even is not None else None,
                "live_price_per_quintal_inr": live_price,
                "price_status": price_meta.get("status", "missing" if not has_live_price else "live"),
                "price_market": market_name,
                "price_locality": locality,
                "is_local_district": is_local,
                "price_arrival_date": arrival_date,
                "price_age_days": _compute_age_days(arrival_date),
                "temp_c": temp_c,
                "missing_inputs": missing,
                "breakdown": {
                    "agronomic_fit": agro_score,
                    "profit_score": profit_score,
                    "value_chain_score": chain_score,
                },
            }
        )

    tier_rank = {"actionable": 3, "needs_calibration": 2, "no_live_quote": 1}
    ranked.sort(
        key=lambda row: (
            tier_rank.get(row["decision_tier"], 0),
            row["overall_score_pct"] is not None,
            row["overall_score_pct"] if row["overall_score_pct"] is not None else -1.0,
            row["is_local_district"],
            row["live_price_per_quintal_inr"] if row["live_price_per_quintal_inr"] is not None else -1.0,
        ),
        reverse=True,
    )
    return ranked


def run_step1_2(plot_input: Dict[str, Any]) -> Dict[str, Any]:
    """Live Step 1-2 runner with compatibility shape for pipeline.py and tests."""
    area_acres = float(plot_input.get("area_acres") or 1.0)
    place_query = str(
        plot_input.get("place_name")
        or plot_input.get("region")
        or "Bengaluru Rural"
    )
    plot_id = str(plot_input.get("plot_id") or "PLOT-01")

    ingested: Dict[str, Any] = {}
    if not plot_input.get("mandi_prices") and not plot_input.get("ranked_crops"):
        try:
            from backend.live_data_engine import ingest_plot_step1

            ingested = ingest_plot_step1(place_query, country_code="IN", commodities=None) or {}
        except Exception:
            ingested = {}

    loc = ingested.get("location") or {}
    region = str(
        plot_input.get("region")
        or loc.get("district")
        or place_query
    )
    region_code = str(
        plot_input.get("region_code")
        or loc.get("region_code")
        or region
    )

    coordinates = (
        plot_input.get("coordinates")
        or ingested.get("coordinates")
        or {}
    )
    soil = (
        plot_input.get("soil_profile")
        or plot_input.get("soil")
        or ingested.get("soil")
        or {}
    )
    weather = (
        plot_input.get("weather_climate")
        or plot_input.get("weather")
        or ingested.get("weather")
        or {}
    )
    mandi_prices = (
        plot_input.get("mandi_prices")
        or ingested.get("mandi_prices")
        or {}
    )

    catalog_rows = plot_input.get("catalog_rows")
    ledger_snapshots = plot_input.get("ledger_snapshots")
    if catalog_rows is None or ledger_snapshots is None:
        try:
            from backend.supabase_store import (
                fetch_catalog_crops,
                fetch_regional_state,
                get_supabase_client,
            )

            sb = get_supabase_client()
            if sb is not None:
                if catalog_rows is None:
                    catalog_rows = fetch_catalog_crops(sb)
                if ledger_snapshots is None:
                    ledger_snapshots = fetch_regional_state(sb, region_code)
        except Exception:
            pass

    step1_payload: Dict[str, Any] = {
        "plot_id": plot_id,
        "region": region,
        "location": {
            "region_code": region_code,
            "district": loc.get("district") or plot_input.get("district") or region,
            "state": loc.get("state") or plot_input.get("state"),
        },
        "coordinates": coordinates,
        "soil": soil,
        "weather": weather,
        "mandi_prices": mandi_prices,
    }

    ranked_crops = score_crops_step2(
        step1_payload=step1_payload,
        area_acres=area_acres,
        ledger_snapshots=ledger_snapshots,
        live_prices_inr_per_q=plot_input.get("live_prices_inr_per_q"),
        catalog_rows=catalog_rows,
        crop_profiles=plot_input.get("crop_profiles"),
        include_unpriced_catalog=bool(plot_input.get("include_unpriced_catalog", True)),
    )

    return {
        "plot_id": plot_id,
        "region": region,
        "region_code": region_code,
        "constraints": {
            "area_acres": area_acres,
            "budget_inr": plot_input.get("budget_inr", 0),
            "season": plot_input.get("season", ""),
            "water_availability": plot_input.get("water_availability", "medium"),
        },
        "coordinates": coordinates,
        "soil_profile": soil,
        "weather_climate": weather,
        "mandi_prices": mandi_prices,
        "ranked_crops": ranked_crops,
        "crops": ranked_crops,
    }