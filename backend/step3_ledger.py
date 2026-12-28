from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.ledger_sync import fetch_supabase_rows, upsert_supabase_row
from backend.live_market import fetch_live_mandi_price
from backend.supabase_store import commit_planting_acres_rpc, get_supabase_client

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB = DATA / "ledger.db"
LAGS_PATH = ROOT / "models" / "real_yield_v1" / "latest_lags.parquet"
HA_TO_ACRE = 2.47105

_BASELINE_CACHE: Optional[Dict[tuple[str, str], float]] = None


def _norm_key(val: str | None) -> str:
    base = (val or "").split("(")[0].split("/")[0]
    return "".join(ch for ch in base.strip().lower() if ch.isalnum())


def _region_tail(region: str) -> str:
    return (region or "").split("-")[-1].strip()


def _load_district_baselines() -> Dict[tuple[str, str], float]:
    global _BASELINE_CACHE
    if _BASELINE_CACHE is not None:
        return _BASELINE_CACHE
    out: Dict[tuple[str, str], float] = {}
    if LAGS_PATH.exists():
        try:
            import pandas as pd

            df = pd.read_parquet(LAGS_PATH)
            dist_col = next((c for c in df.columns if "district" in c.lower()), None)
            crop_col = next((c for c in df.columns if "crop" in c.lower()), None)
            area_col = next((c for c in df.columns if "area" in c.lower()), None)
            if dist_col and crop_col and area_col:
                grouped = df.groupby([dist_col, crop_col], as_index=False)[area_col].mean()
                for _, row in grouped.iterrows():
                    d_key = _norm_key(str(row[dist_col]))
                    c_key = _norm_key(str(row[crop_col]))
                    acres = float(row[area_col] or 0.0) * HA_TO_ACRE
                    if d_key and c_key and acres > 0:
                        out[(d_key, c_key)] = acres
        except Exception:
            pass
    _BASELINE_CACHE = out
    return out


def _estimate_baseline_planted_and_cap(region: str, crop_name: str) -> tuple[float, float]:
    d_key = _norm_key(_region_tail(region))
    c_key = _norm_key(crop_name)
    baselines = _load_district_baselines()
    hist_acres = baselines.get((d_key, c_key), 0.0)
    if hist_acres > 0:
        cap = max(round(hist_acres * 1.35, 1), 500.0)
        planted = round(min(hist_acres, cap * 0.92), 1)
        return planted, cap

    digest = int(hashlib.sha256(f"{d_key}:{c_key}".encode("utf-8")).hexdigest()[:8], 16)
    cap = 1000.0
    planted = round(180.0 + (digest % 540), 1)
    return planted, cap


def connect(db: str | Path = DB) -> sqlite3.Connection:
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    ensure_tables(con)
    return con


def ensure_tables(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            region TEXT NOT NULL,
            crop TEXT NOT NULL,
            planted REAL NOT NULL DEFAULT 0.0,
            capacity REAL NOT NULL DEFAULT 1000.0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(region, crop)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS plot_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plot_id TEXT NOT NULL,
            region TEXT NOT NULL,
            crop TEXT NOT NULL,
            area_acres REAL NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    con.commit()


def sync_ledger_from_supabase(region: str, db: str | Path = DB) -> int:
    synced = 0
    tail = _region_tail(region)
    rows = fetch_supabase_rows("regional_ledger", {"region_code": region})
    if not rows and tail != region:
        rows = fetch_supabase_rows("regional_ledger", {})
        rows = [
            r
            for r in rows
            if _norm_key(_region_tail(str(r.get("region_code") or ""))) == _norm_key(tail)
        ]
    if not rows:
        rows = fetch_supabase_rows("ledger", {"region": region})

    if not rows:
        return 0

    con = connect(db)
    try:
        for r in rows:
            crop = r.get("crop_name") or r.get("crop")
            if not crop:
                continue
            planted = float(r.get("planted_acres") or r.get("planted") or 0.0)
            cap = float(r.get("max_acres") or r.get("capacity") or 1000.0)
            con.execute(
                """
                INSERT INTO ledger (region, crop, planted, capacity)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(region, crop) DO UPDATE SET
                    planted=excluded.planted,
                    capacity=excluded.capacity,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (region, crop, planted, cap),
            )
            synced += 1
        con.commit()
    finally:
        con.close()
    return synced


def seed_default_capacities(
    region: str,
    crop_names: List[str],
    db: str | Path = DB,
    use_baselines: bool = True,
) -> None:
    con = connect(db)
    try:
        for cname in crop_names:
            if not cname:
                continue
            row = con.execute(
                "SELECT id, planted, capacity FROM ledger WHERE LOWER(region)=LOWER(?) AND LOWER(crop)=LOWER(?)",
                (region, cname),
            ).fetchone()
            if row is None:
                planted, cap = (
                    _estimate_baseline_planted_and_cap(region, cname)
                    if use_baselines
                    else (0.0, 1000.0)
                )
                con.execute(
                    "INSERT OR IGNORE INTO ledger (region, crop, planted, capacity) VALUES (?, ?, ?, ?)",
                    (region, cname, planted, cap),
                )
            elif use_baselines and float(row["planted"] or 0.0) == 0.0:
                planted, cap = _estimate_baseline_planted_and_cap(region, cname)
                con.execute(
                    "UPDATE ledger SET planted=?, capacity=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (planted, cap, row["id"]),
                )
        con.commit()
    finally:
        con.close()


def get_crop_saturation(
    region: str,
    crop_name: str,
    db: str | Path = DB,
    auto_seed: bool = True,
) -> Dict[str, Any]:
    key = _norm_key(crop_name)
    con = connect(db)
    try:
        rows = con.execute(
            "SELECT id, crop, planted, capacity FROM ledger WHERE LOWER(region)=LOWER(?)",
            (region,),
        ).fetchall()
        match = next((r for r in rows if _norm_key(r["crop"]) == key), None)
        if not match:
            planted, cap = (
                _estimate_baseline_planted_and_cap(region, crop_name)
                if auto_seed
                else (0.0, 1000.0)
            )
            con.execute(
                "INSERT OR IGNORE INTO ledger (region, crop, planted, capacity) VALUES (?, ?, ?, ?)",
                (region, crop_name, planted, cap),
            )
            con.commit()
        else:
            planted = float(match["planted"] or 0.0)
            cap = max(float(match["capacity"] or 1000.0), 1.0)
            if planted == 0.0 and auto_seed:
                planted, cap = _estimate_baseline_planted_and_cap(region, crop_name)
                con.execute(
                    "UPDATE ledger SET planted=?, capacity=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (planted, cap, match["id"]),
                )
                con.commit()

        sat = round((planted / max(cap, 1.0)) * 100.0, 1)
        status = "high" if sat >= 85.0 else ("moderate" if sat >= 60.0 else "low")
        return {"planted": planted, "capacity": cap, "saturation_pct": sat, "status": status}
    finally:
        con.close()


def record_approval(
    crop_name: str,
    plot_id: str,
    region: str,
    area_acres: float,
    db: str | Path = DB,
) -> Dict[str, Any]:
    key = _norm_key(crop_name)
    add_ac = max(float(area_acres or 0.0), 0.0)
    con = connect(db)
    try:
        rows = con.execute(
            "SELECT id, crop, planted, capacity FROM ledger WHERE LOWER(region)=LOWER(?)",
            (region,),
        ).fetchall()
        match = next((r for r in rows if _norm_key(r["crop"]) == key), None)
        if match:
            target_crop = match["crop"]
            new_planted = float(match["planted"] or 0.0) + add_ac
            cap = max(float(match["capacity"] or 1000.0), 1.0)
            con.execute(
                "UPDATE ledger SET planted=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (new_planted, match["id"]),
            )
        else:
            target_crop = crop_name
            new_planted = add_ac
            cap = 1000.0
            con.execute(
                "INSERT INTO ledger (region, crop, planted, capacity) VALUES (?, ?, ?, ?)",
                (region, target_crop, new_planted, cap),
            )

        con.execute(
            "INSERT INTO plot_approvals (plot_id, region, crop, area_acres) VALUES (?, ?, ?, ?)",
            (plot_id, region, target_crop, add_ac),
        )
        con.commit()

        upsert_supabase_row(
            "ledger",
            {
                "region": region,
                "crop": target_crop,
                "planted": round(new_planted, 2),
                "capacity": round(cap, 2),
            },
            on_conflict="region,crop",
        )

        sat_pct = round((new_planted / cap) * 100.0, 1)
        return {
            "region": region,
            "crop": target_crop,
            "canonical_key": key,
            "planted": round(new_planted, 2),
            "capacity": round(cap, 2),
            "saturation_pct": sat_pct,
        }
    finally:
        con.close()


def _resolve_supabase_crop_name(sb: Any, region_code: str, crop_id: str) -> str:
    target_key = _norm_key(crop_id)
    try:
        rows = (
            sb.table("regional_ledger")
            .select("crop_name")
            .eq("region_code", region_code)
            .execute()
            .data
            or []
        )
        for row in rows:
            cname = str(row.get("crop_name") or "").strip()
            if cname and _norm_key(cname) == target_key:
                return cname
    except Exception:
        pass
    return crop_id


def on_approve(
    crop_id: str,
    plot_id: str,
    region: str,
    area_acres: float,
    db: str | Path = DB,
    sync_supabase: bool = True,
) -> Dict[str, Any]:
    res = record_approval(
        crop_name=crop_id,
        plot_id=plot_id,
        region=region,
        area_acres=area_acres,
        db=db,
    )

    if sync_supabase:
        sb_mod = sys.modules.get("backend.supabase_store")
        get_client = getattr(sb_mod, "get_supabase_client", get_supabase_client)
        commit_rpc = getattr(sb_mod, "commit_planting_acres_rpc", commit_planting_acres_rpc)
        sb = get_client()
        if sb is not None:
            resolved_crop = _resolve_supabase_crop_name(sb, region, crop_id)
            commit_rpc(sb, region, resolved_crop, float(area_acres))
            res["supabase_crop_name"] = resolved_crop

    return {
        **res,
        "canonical_key": _norm_key(crop_id),
        "committed_acres": float(area_acres),
    }


def rank_candidates_step3(
    candidates: List[Dict[str, Any]],
    region: str,
    area_acres: float,
    budget_inr: float,
    state: str = "Karnataka",
    weather: Optional[Dict[str, Any]] = None,
    force_refresh: bool = False,
    db: str | Path = DB,
) -> List[Dict[str, Any]]:
    synced = sync_ledger_from_supabase(region, db=db)
    seed_default_capacities(
        region,
        [c.get("crop_name", "") for c in candidates],
        db=db,
        use_baselines=(synced == 0),
    )

    valid = [c for c in candidates if str(c.get("crop_name") or "").strip()]
    if not valid:
        return []

    affordable = (
        [c for c in valid if float(c.get("estimated_cost_inr") or 0.0) <= budget_inr]
        if budget_inr > 0
        else list(valid)
    )
    using_budget_fallback = False
    if affordable:
        pool = affordable
    else:
        pool = list(valid)
        using_budget_fallback = True

    rain_mm = float((weather or {}).get("forecast_rain_mm") or 0.0)
    ranked: List[Dict[str, Any]] = []

    for c in pool:
        cname = str(c.get("crop_name") or "").strip()
        cost = float(c.get("estimated_cost_inr") or 0.0)
        fit = float(c.get("fit_score") or 0.0)

        yr = c.get("yield_range_quintals") or {}
        exp_q = float(yr.get("expected") or 0.0)
        if exp_q <= 0 and isinstance(c.get("yield_range"), (list, tuple)) and len(c["yield_range"]) >= 2:
            exp_q = ((float(c["yield_range"][0]) + float(c["yield_range"][1])) / 2.0) * float(area_acres)

        price_info = fetch_live_mandi_price(cname, state=state, db=db, force_refresh=force_refresh)
        price_q = float(c.get("live_price_per_quintal_inr") or price_info["modal_price_inr_q"])
        gross_rev = price_q * exp_q
        net_profit = round(gross_rev - cost)

        sat_info = get_crop_saturation(region, cname, db=db)
        sat_pct = sat_info["saturation_pct"]

        sat_penalty = max(0.0, (sat_pct - 50.0) * 0.008)
        perish_penalty = 0.0
        is_leafy = str(c.get("perishability") or "").lower() == "high" or _norm_key(cname) in {
            "palak", "spinach", "methi", "fenugreek", "coriander", "corianderleaves",
            "amaranth", "amaranthus", "mint", "pudina",
        }
        if is_leafy and rain_mm >= 45.0:
            perish_penalty = 0.08

        budget_penalty = 0.12 if (using_budget_fallback and budget_inr > 0 and cost > budget_inr) else 0.0
        profit_norm = max(0.0, min(1.0, net_profit / max(budget_inr * 2.5, 50000.0)))
        composite = round(
            max(0.01, (0.45 * fit) + (0.45 * profit_norm) - sat_penalty - perish_penalty - budget_penalty),
            4,
        )

        why_parts = [
            f"Fit {fit * 100:.0f}%",
            f"Mandi ₹{price_q:,.0f}/q ({price_info['source']})",
            f"Saturation {sat_pct:.1f}%",
        ]
        if budget_penalty > 0:
            why_parts.append("Exceeds budget (fallback rank)")
        if perish_penalty > 0:
            why_parts.append("Rain-perishability caution")

        ranked.append(
            {
                **c,
                "score": composite,
                "live_price_per_quintal_inr": price_q,
                "price_source": price_info["source"],
                "price_arrival_date": price_info.get("arrival_date"),
                "price_is_stale": price_info.get("is_stale", False),
                "bundle_price_inr": price_info.get("bundle_price_inr"),
                "expected_return_or_profit": net_profit,
                "saturation_pct": sat_pct,
                "saturation_status": sat_info["status"],
                "budget_fallback": using_budget_fallback,
                "why_ranked": " · ".join(why_parts),
            }
        )

    ranked.sort(key=lambda x: (-x["score"], -x["expected_return_or_profit"]))
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
    return ranked


def simulate_oversupply_scenarios(
    crop: Dict[str, Any],
    region: str,
    area_acres: float,
    db: str | Path = DB,
) -> Dict[str, Any]:
    cname = str(crop.get("crop_name") or "Crop")
    cost = float(crop.get("estimated_cost_inr") or 30000.0)
    yr = crop.get("yield_range_quintals") or {}
    exp_q = max(float(yr.get("expected") or 40.0), 1.0)
    base_price = float(crop.get("live_price_per_quintal_inr") or 2400.0)

    sat_info = get_crop_saturation(region, cname, db=db)
    base_planted = sat_info["planted"]
    cap = sat_info["capacity"]

    break_even = round(cost / exp_q, 2)
    scenarios = []
    for extra in (0, 50, 150, 300, 500):
        new_sat = ((base_planted + extra) / cap) * 100.0
        drop_factor = max(0.45, 1.0 - max(0.0, (new_sat - 40.0) * 0.0045))
        adj_price = round(base_price * drop_factor, 1)
        proj_profit = round((adj_price * exp_q) - cost)
        scenarios.append(
            {
                "extra_acres": extra,
                "regional_saturation_pct": round(new_sat, 1),
                "projected_price_inr_q": adj_price,
                "profit": proj_profit,
            }
        )

    return {
        "crop_name": cname,
        "break_even_price": break_even,
        "scenarios": scenarios,
    }


def simulate(
    payload: Dict[str, Any],
    crop_name: str,
    db: str | Path = DB,
) -> Dict[str, Any] | None:
    region = str(payload.get("region") or "Hassan")
    area = float((payload.get("constraints") or {}).get("area_acres") or 2.0)
    pool = (
        payload.get("ranked_crops")
        or payload.get("candidate_crops")
        or payload.get("crops")
        or []
    )
    target = next((c for c in pool if str(c.get("crop_name", "")).lower() == crop_name.lower()), None)
    if target is None:
        target = {"crop_name": crop_name}
    return simulate_oversupply_scenarios(target, region=region, area_acres=area, db=db)