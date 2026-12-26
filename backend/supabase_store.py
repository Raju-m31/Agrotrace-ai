import os
from typing import Any, Dict, List, Optional
from supabase import Client, create_client


def get_supabase_client() -> Optional[Client]:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if not url or not key:
        return None
    return create_client(url, key)


def fetch_catalog_crops(sb: Client) -> List[Dict[str, Any]]:
    rows = (
        sb.table("crop_catalog")
        .select(
            "crop_name,commodity_agmarknet,category,yield_q_per_acre,"
            "break_even_per_quintal_inr,ph_min,ph_max,moisture_min,moisture_max"
        )
        .order("crop_name")
        .execute()
        .data
        or []
    )
    return rows


def fetch_regional_state(sb: Client, region_code: str) -> Dict[str, Dict[str, Any]]:
    ledger_rows = (
        sb.table("regional_ledger")
        .select("crop_name,planted_acres,mandi_capacity_acres,channel_availability_score")
        .eq("region_code", region_code)
        .execute()
        .data
        or []
    )
    channel_rows = (
        sb.table("post_harvest_channel_ledger")
        .select("crop_name,channel_type,committed_quintals,capacity_quintals")
        .eq("region_code", region_code)
        .execute()
        .data
        or []
    )

    channels_by_crop: Dict[str, List[Dict[str, Any]]] = {}
    for ch in channel_rows:
        cap = float(ch.get("capacity_quintals") or 0.0)
        committed = float(ch.get("committed_quintals") or 0.0)
        channels_by_crop.setdefault(ch["crop_name"], []).append({
            "channel_type": ch["channel_type"],
            "committed_quintals": committed,
            "capacity_quintals": cap,
            "utilization_pct": round((committed / cap) * 100.0, 1) if cap > 0 else 0.0,
        })

    out: Dict[str, Dict[str, Any]] = {}
    for row in ledger_rows:
        planted = float(row.get("planted_acres") or 0.0)
        cap = float(row.get("mandi_capacity_acres") or 0.0)
        sat_pct = round((planted / cap) * 100.0, 1) if cap > 0 else None
        crop = row["crop_name"]
        out[crop] = {
            "planted_acres": planted,
            "mandi_capacity_acres": cap,
            "saturation_pct": sat_pct,
            "channel_availability_score": float(row.get("channel_availability_score") or 0.0),
            "channels": channels_by_crop.get(crop, []),
        }
    return out


def register_discovered_crops(sb: Client, mandi_prices: Dict[str, Dict[str, Any]]) -> None:
    rows = [
        {"crop_name": comm, "commodity_agmarknet": comm, "category": "discovered"}
        for comm, info in mandi_prices.items()
        if info.get("modal_price_inr") is not None
    ]
    if rows:
        sb.table("crop_catalog").upsert(
            rows, on_conflict="crop_name", ignore_duplicates=True
        ).execute()


def upsert_mandi_cache(sb: Client, state: str, mandi_prices: Dict[str, Dict[str, Any]]) -> None:
    payload = []
    for commodity, info in mandi_prices.items():
        if info.get("modal_price_inr") is None:
            continue
        payload.append({
            "state": state,
            "commodity": commodity,
            "market": info.get("market"),
            "arrival_date": info.get("arrival_date"),
            "modal_price_inr": float(info["modal_price_inr"]),
            "source_status": info.get("status", "live"),
        })
    if payload:
        sb.table("mandi_price_cache").upsert(payload, on_conflict="state,commodity").execute()


def log_step1_run(sb: Client, place_query: str, step1: Dict[str, Any]) -> None:
    loc = step1["location"]
    sb.table("plot_ingestion_runs").insert({
        "place_query": place_query,
        "region_code": loc["region_code"],
        "latitude": loc["latitude"],
        "longitude": loc["longitude"],
        "weather_json": step1["weather"],
        "soil_json": step1["soil"],
        "mandi_prices_json": step1["mandi_prices"],
    }).execute()


def commit_planting_acres_rpc(
    sb: Client, region_code: str, crop_name: str, delta_acres: float
) -> List[Dict[str, Any]]:
    res = sb.rpc(
        "commit_planting_acres",
        {
            "p_region_code": region_code,
            "p_crop_name": crop_name,
            "p_delta_acres": delta_acres,
        },
    ).execute()
    return res.data or []