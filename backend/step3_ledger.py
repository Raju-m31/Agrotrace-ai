from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA = BASE_DIR / "data"
DB = DATA / "regional_ledger.db"


def _canonical_key(name: str | None) -> str:
    cleaned = re.sub(r"\([^)]*\)", " ", (name or "").strip().lower())
    cleaned = cleaned.split("/", 1)[0]
    key = re.sub(r"[^a-z0-9]+", "", cleaned)
    return key or re.sub(r"\s+", " ", (name or "").strip().lower())


def _region_variants(region: str | None, region_code: str | None = None) -> list[str]:
    """Return normalized candidate region keys so district name and region_code stay synced."""
    raw = [r.strip() for r in (region_code, region) if r and str(r).strip()]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        low = item.lower()
        if low not in seen:
            seen.add(low)
            out.append(item)
        # If region_code is like 'IN-KARN-Hassan', also extract trailing district 'Hassan'
        if "-" in item:
            tail = item.rsplit("-", 1)[-1].strip()
            if tail and tail.lower() not in seen:
                seen.add(tail.lower())
                out.append(tail)
    return out or ["default"]


def connect(db: str | Path = DB) -> sqlite3.Connection:
    db_path = Path(db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS ledger(
            region TEXT,
            crop TEXT,
            planted REAL,
            capacity REAL CHECK(capacity > 0),
            price REAL,
            cost REAL,
            PRIMARY KEY(region, crop)
        )"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS approvals(
            plot_id TEXT PRIMARY KEY,
            region TEXT,
            crop TEXT,
            acres REAL
        )"""
    )
    return con


def _find_crop(crops: list[dict[str, Any]], crop_name: str) -> dict[str, Any] | None:
    target = crop_name.strip().lower()
    if not target:
        return None

    exact = next(
        (c for c in crops if str(c.get("crop_name", "")).strip().lower() == target),
        None,
    )
    if exact is not None:
        return exact

    target_key = _canonical_key(target)
    canonical_match = next(
        (
            c
            for c in crops
            if _canonical_key(str(c.get("canonical_key") or c.get("crop_name") or "")) == target_key
        ),
        None,
    )
    if canonical_match is not None:
        return canonical_match

    return next(
        (c for c in crops if target in str(c.get("crop_name", "")).strip().lower()),
        None,
    )


def _fetch_live_supabase_ledger(region_code: str) -> dict[str, dict[str, Any]]:
    if not region_code:
        return {}
    try:
        from backend.supabase_store import fetch_regional_state, get_supabase_client

        sb = get_supabase_client()
        if sb is None:
            return {}
        raw = fetch_regional_state(sb, region_code) or {}
        return {_canonical_key(k): v for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        return {}


def resolve_ledger_crop_name(
    sb: Any,
    region_code: str,
    crop_name: str,
) -> str:
    """Map APMC/variant labels like 'Paddy(Common)' to the stored regional_ledger crop_name."""
    if not region_code:
        return crop_name.strip()
    try:
        rows = (
            sb.table("regional_ledger")
            .select("crop_name")
            .eq("region_code", region_code)
            .execute()
            .data
            or []
        )
    except Exception:
        return crop_name.strip()

    target = _canonical_key(crop_name)
    for row in rows:
        if not isinstance(row, dict):
            continue
        stored = str(row.get("crop_name") or "").strip()
        if stored and _canonical_key(stored) == target:
            return stored
    return crop_name.strip()


def _lookup_ledger_row(
    con: sqlite3.Connection,
    region_candidates: list[str],
    crop_key: str,
) -> sqlite3.Row | None:
    for reg in region_candidates:
        row = con.execute(
            "SELECT * FROM ledger WHERE LOWER(TRIM(region))=LOWER(TRIM(?)) AND crop=?",
            (reg, crop_key),
        ).fetchone()
        if row is not None:
            return row
    return None


def _hydrate_ledger_from_live(
    con: sqlite3.Connection,
    primary_region: str,
    region_candidates: list[str],
    crop_item: dict[str, Any],
    live_snapshot: dict[str, Any] | None,
) -> sqlite3.Row | None:
    crop_key = _canonical_key(crop_item.get("crop_name"))
    if not crop_key:
        return None

    existing = _lookup_ledger_row(con, region_candidates, crop_key)

    live_price = crop_item.get("live_price_per_quintal_inr")
    cost_per_acre = crop_item.get("cost_per_acre")

    planted: float | None = None
    capacity: float | None = None
    if live_snapshot:
        if live_snapshot.get("planted_acres") is not None:
            planted = float(live_snapshot["planted_acres"])
        if live_snapshot.get("capacity_acres") is not None and float(live_snapshot["capacity_acres"]) > 0:
            capacity = float(live_snapshot["capacity_acres"])
        elif (
            planted is not None
            and live_snapshot.get("saturation_pct") is not None
            and float(live_snapshot["saturation_pct"]) > 0
        ):
            capacity = max(1.0, planted / (float(live_snapshot["saturation_pct"]) / 100.0))

    if existing is None:
        if planted is None and capacity is None and live_price is None and cost_per_acre is None:
            return None
        with con:
            con.execute(
                "INSERT OR REPLACE INTO ledger(region, crop, planted, capacity, price, cost) VALUES(?,?,?,?,?,?)",
                (
                    primary_region,
                    crop_key,
                    planted if planted is not None else 0.0,
                    capacity if (capacity is not None and capacity > 0) else 1000.0,
                    float(live_price) if live_price is not None else None,
                    float(cost_per_acre) if cost_per_acre is not None else None,
                ),
            )
        return _lookup_ledger_row(con, [primary_region], crop_key)

    target_region = str(existing["region"])
    new_planted = planted if planted is not None else float(existing["planted"] or 0.0)
    new_capacity = (
        capacity
        if (capacity is not None and capacity > 0)
        else float(existing["capacity"] or 1000.0)
    )
    new_price = float(live_price) if live_price is not None else existing["price"]
    new_cost = float(cost_per_acre) if cost_per_acre is not None else existing["cost"]

    with con:
        con.execute(
            """
            UPDATE ledger
            SET planted=?, capacity=?, price=?, cost=?
            WHERE region=? AND crop=?
            """,
            (new_planted, new_capacity, new_price, new_cost, target_region, crop_key),
        )

    return con.execute(
        "SELECT * FROM ledger WHERE region=? AND crop=?",
        (target_region, crop_key),
    ).fetchone()


def _extract_yield_range(crop_item: dict[str, Any], area_acres: float) -> tuple[float, float] | None:
    safe_area = max(area_acres, 0.1)
    if (
        "yield_range" in crop_item
        and isinstance(crop_item["yield_range"], (list, tuple))
        and len(crop_item["yield_range"]) >= 2
    ):
        return float(crop_item["yield_range"][0]), float(crop_item["yield_range"][1])

    yr = crop_item.get("yield_range_quintals")
    if isinstance(yr, dict) and (yr.get("low") is not None or yr.get("expected") is not None):
        low_pa = float(yr.get("low", 0.0)) / safe_area
        high_pa = float(yr.get("high", yr.get("expected", 0.0))) / safe_area
        return low_pa, high_pa

    exp_q = crop_item.get("expected_quintals")
    if exp_q is not None:
        per_acre = float(exp_q) / safe_area
        return per_acre, per_acre

    return None


def _normalize_step2(step2: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if "plot" in step2 and isinstance(step2["plot"], dict):
        plot_raw = step2["plot"]
        area = max(float(plot_raw.get("area_acres", 1.0)), 0.1)
        plot = {
            "plot_id": plot_raw.get("plot_id", "PLOT-01"),
            "region": str(plot_raw.get("region") or step2.get("region") or ""),
            "region_code": str(plot_raw.get("region_code") or step2.get("region_code") or ""),
            "area_acres": area,
            "budget": plot_raw.get("budget", plot_raw.get("budget_inr")),
        }
        crops_raw = step2.get("crops") or step2.get("ranked_crops") or []
    else:
        constraints = step2.get("constraints") or {}
        location = step2.get("location") or {}
        area = max(float(constraints.get("area_acres", step2.get("area_acres", 1.0))), 0.1)
        plot = {
            "plot_id": step2.get("plot_id", "PLOT-01"),
            "region": str(step2.get("region") or location.get("district") or ""),
            "region_code": str(step2.get("region_code") or location.get("region_code") or ""),
            "area_acres": area,
            "budget": constraints.get("budget_inr", step2.get("budget_inr")),
        }
        crops_raw = (
            step2.get("candidate_crops")
            or step2.get("crops")
            or step2.get("ranked_crops")
            or []
        )

    normalized_crops: list[dict[str, Any]] = []
    for c in crops_raw:
        if not isinstance(c, dict):
            continue
        crop_name = str(c.get("crop_name") or c.get("crop_id") or "").strip()
        if not crop_name:
            continue

        est_total_cost = c.get("estimated_cost_inr")
        cost_per_acre = (float(est_total_cost) / area) if est_total_cost is not None else None
        if cost_per_acre is None and c.get("cost_per_acre") is not None:
            cost_per_acre = float(c["cost_per_acre"])

        live_price = c.get("live_price_per_quintal_inr")
        fit = c.get("ml_fit_score") if c.get("ml_fit_score") is not None else c.get("fit_score")
        if fit is None and c.get("overall_score_pct") is not None:
            fit = float(c["overall_score_pct"]) / 100.0

        normalized_crops.append({
            "crop_name": crop_name,
            "canonical_key": _canonical_key(c.get("canonical_key") or crop_name),
            "decision_tier": c.get("decision_tier"),
            "fit_score": float(fit) if fit is not None else None,
            "yield_range": _extract_yield_range(c, area),
            "risk_flags": list(c.get("risk_flags") or []),
            "cost_per_acre": cost_per_acre,
            "live_price_per_quintal_inr": float(live_price) if live_price is not None else None,
            "break_even_per_quintal_inr": (
                float(c["break_even_per_quintal_inr"])
                if c.get("break_even_per_quintal_inr") is not None
                else None
            ),
            "saturation_pct": (
                float(c["saturation_pct"])
                if c.get("saturation_pct") is not None
                else None
            ),
            "is_local_district": bool(c.get("is_local_district")),
        })

    return plot, normalized_crops


def rank_crops(
    step2: dict[str, Any],
    db: str | Path = DB,
    top_n: int = 3,
    use_live_supabase: bool = True,
) -> list[dict[str, Any]]:
    plot, crops = _normalize_step2(step2)
    region_candidates = _region_variants(plot["region"], plot["region_code"])
    primary_region = plot["region"] or plot["region_code"] or "default"
    area = plot["area_acres"]
    budget = float(plot["budget"]) if plot["budget"] is not None else None

    live_snapshots = _fetch_live_supabase_ledger(plot["region_code"]) if use_live_supabase else {}

    con = connect(db)
    results: list[dict[str, Any]] = []
    try:
        for c in crops:
            snap = live_snapshots.get(c["canonical_key"])
            row = _hydrate_ledger_from_live(con, primary_region, region_candidates, c, snap)

            unit_price = c["live_price_per_quintal_inr"]
            if unit_price is None and row is not None and row["price"] is not None:
                unit_price = float(row["price"])

            cost_per_acre = c["cost_per_acre"]
            if cost_per_acre is None and row is not None and row["cost"] is not None:
                cost_per_acre = float(row["cost"])

            total_cost = (cost_per_acre * area) if cost_per_acre is not None else None
            if budget is not None and budget > 0 and total_cost is not None and total_cost > budget:
                continue

            planted_acres: float | None = float(row["planted"]) if (row is not None and row["planted"] is not None) else None
            capacity_acres: float | None = float(row["capacity"]) if (row is not None and row["capacity"] is not None) else None

            if capacity_acres is not None and capacity_acres > 0:
                pct: float | None = 100.0 * ((planted_acres or 0.0) + area) / capacity_acres
            elif c["saturation_pct"] is not None:
                pct = c["saturation_pct"]
            else:
                pct = None

            if pct is None:
                status, penalty = "uncalibrated", 1.0
            elif pct >= 90.0:
                status, penalty = "high", 0.15
            elif pct >= 70.0:
                status, penalty = "moderate", max(0.30, 1.0 - (pct - 50.0) / 70.0)
            else:
                status, penalty = "low", 1.0

            avg_yield = (sum(c["yield_range"]) / 2.0) if c["yield_range"] is not None else None
            profit: float | None = None
            if unit_price is not None and avg_yield is not None:
                gross = avg_yield * area * unit_price
                if total_cost is not None:
                    profit = gross - total_cost
                elif c["break_even_per_quintal_inr"] is not None:
                    profit = (unit_price - c["break_even_per_quintal_inr"]) * avg_yield * area
                else:
                    profit = gross

            n_flags = len([f for f in c["risk_flags"] if f != "low_risk"])
            risk = max(0.5, 1.0 - 0.1 * n_flags)
            fit = c["fit_score"]

            score: float | None = None
            if unit_price is not None:
                if profit is not None and fit is not None:
                    score = (profit * fit * penalty * risk) if profit > 0 else profit
                elif fit is not None:
                    score = fit * 100.0 * penalty * risk

            results.append({
                "crop_name": c["crop_name"],
                "canonical_key": c["canonical_key"],
                "decision_tier": c["decision_tier"] or ("no_live_quote" if unit_price is None else "needs_calibration"),
                "live_price_per_quintal_inr": unit_price,
                "expected_return_or_profit": round(profit) if profit is not None else None,
                "planted_acres": planted_acres,
                "capacity_acres": capacity_acres,
                "saturation_status": status,
                "saturation_pct": round(pct, 1) if pct is not None else None,
                "score": round(score, 1) if score is not None else None,
                "why_ranked": (
                    f"Price={'Rs ' + format(unit_price, ',.0f') + '/q' if unit_price is not None else 'missing'}, "
                    f"fit={f'{fit:.0%}' if fit is not None else 'n/a'}, "
                    f"saturation={status}{f' ({pct:.0f}%)' if pct is not None else ''}, "
                    f"{n_flags} risk flag(s)"
                ),
            })
    finally:
        con.close()

    tier_rank = {"actionable": 3, "needs_calibration": 2, "no_live_quote": 1}
    ranked = sorted(
        results,
        key=lambda r: (
            tier_rank.get(str(r.get("decision_tier") or ""), 0),
            r["score"] is not None,
            r["score"] if r["score"] is not None else -1e12,
            r["live_price_per_quintal_inr"] if r["live_price_per_quintal_inr"] is not None else -1.0,
        ),
        reverse=True,
    )
    limited = ranked[:top_n] if top_n else ranked
    for position, crop in enumerate(limited, start=1):
        crop["rank"] = position
    return limited


def on_approve(
    crop_id: str,
    plot_id: str,
    region: str,
    area_acres: float,
    db: str | Path = DB,
    sync_supabase: bool = False,
) -> dict[str, Any]:
    if area_acres < 0:
        raise ValueError("area_acres must be non-negative.")

    crop_key = _canonical_key(crop_id)
    candidates = _region_variants(region)
    con = connect(db)
    rpc_response = None
    try:
        with con:
            old = con.execute("SELECT * FROM approvals WHERE plot_id=?", (plot_id,)).fetchone()
            old_delta = 0.0
            if old:
                old_delta = -float(old["acres"])
                con.execute(
                    "UPDATE ledger SET planted = MAX(0.0, planted - ?) WHERE LOWER(TRIM(region))=LOWER(TRIM(?)) AND crop=?",
                    (old["acres"], old["region"], old["crop"]),
                )

            existing = _lookup_ledger_row(con, candidates, crop_key)
            target_region = str(existing["region"]) if existing is not None else (candidates[-1] if candidates else region)

            if existing is None:
                con.execute(
                    "INSERT INTO ledger(region, crop, planted, capacity, price, cost) VALUES(?,?,?,?,?,?)",
                    (target_region, crop_key, 0.0, 1000.0, None, None),
                )

            con.execute(
                "UPDATE ledger SET planted = planted + ? WHERE region=? AND crop=?",
                (float(area_acres), target_region, crop_key),
            )
            con.execute(
                "INSERT OR REPLACE INTO approvals(plot_id, region, crop, acres) VALUES(?,?,?,?)",
                (plot_id, target_region, crop_key, float(area_acres)),
            )
            row = con.execute(
                "SELECT planted, capacity FROM ledger WHERE region=? AND crop=?",
                (target_region, crop_key),
            ).fetchone()

        if sync_supabase:
            from backend.supabase_store import commit_planting_acres_rpc, get_supabase_client

            sb = get_supabase_client()
            if sb is not None:
                if old and old["crop"] != crop_key and old_delta != 0.0:
                    old_resolved = resolve_ledger_crop_name(sb, old["region"], old["crop"])
                    commit_planting_acres_rpc(sb, old["region"], old_resolved, old_delta)
                net_delta = float(area_acres) + (old_delta if (old and old["crop"] == crop_key) else 0.0)
                if net_delta != 0.0:
                    resolved_crop = resolve_ledger_crop_name(sb, region, crop_id)
                    rpc_response = commit_planting_acres_rpc(sb, region, resolved_crop, net_delta)

        assert row is not None
        sat_pct = round(100.0 * float(row["planted"]) / max(float(row["capacity"]), 1.0), 1)
        result: dict[str, Any] = {
            "crop_name": crop_id,
            "canonical_key": crop_key,
            "region": target_region,
            "committed_acres": float(row["planted"]),
            "saturation_pct": sat_pct,
        }
        if rpc_response is not None:
            result["supabase_rpc"] = rpc_response
        return result
    finally:
        con.close()


def simulate(
    step2: dict[str, Any],
    crop_name: str,
    extra_acres: tuple[float, ...] = (0, 100, 200, 400),
    db: str | Path = DB,
    use_live_supabase: bool = True,
) -> dict[str, Any]:
    plot, crops = _normalize_step2(step2)
    region_candidates = _region_variants(plot["region"], plot["region_code"])
    primary_region = plot["region"] or plot["region_code"] or "default"
    area = plot["area_acres"]

    crop = _find_crop(crops, crop_name)
    if crop is None:
        raise ValueError(f"Crop '{crop_name}' not found in step2 candidates")

    live_snapshots = _fetch_live_supabase_ledger(plot["region_code"]) if use_live_supabase else {}
    snap = live_snapshots.get(crop["canonical_key"])

    con = connect(db)
    try:
        row = _hydrate_ledger_from_live(con, primary_region, region_candidates, crop, snap)
    finally:
        con.close()

    base_price = crop["live_price_per_quintal_inr"]
    if base_price is None and row is not None and row["price"] is not None:
        base_price = float(row["price"])

    cost_per_acre = crop["cost_per_acre"]
    if cost_per_acre is None and row is not None and row["cost"] is not None:
        cost_per_acre = float(row["cost"])

    qty = ((sum(crop["yield_range"]) / 2.0) * area) if crop["yield_range"] is not None else None
    total_cost = (cost_per_acre * area) if cost_per_acre is not None else None
    capacity = max(float(row["capacity"]), 1.0) if (row is not None and row["capacity"] is not None) else 1000.0
    planted = float(row["planted"] or 0.0) if row is not None else 0.0

    scenarios = []
    for extra in extra_acres:
        fall = min(0.6, 0.5 * float(extra) / capacity)
        sim_price = round(base_price * (1.0 - fall), 2) if base_price is not None else None
        sim_profit: int | None = None
        if sim_price is not None and qty is not None:
            if total_cost is not None:
                sim_profit = round(qty * sim_price - total_cost)
            elif crop["break_even_per_quintal_inr"] is not None:
                sim_profit = round((sim_price - crop["break_even_per_quintal_inr"]) * qty)

        scenarios.append({
            "extra_acres": extra,
            "saturation_pct": round(100.0 * (planted + area + float(extra)) / capacity, 1),
            "price": sim_price,
            "profit": sim_profit,
        })

    break_even_price: float | int | None = None
    if total_cost is not None and qty is not None and qty > 0:
        break_even_price = round(total_cost / qty)
    elif crop["break_even_per_quintal_inr"] is not None:
        break_even_price = crop["break_even_per_quintal_inr"]

    return {
        "crop_name": crop["crop_name"],
        "break_even_price": break_even_price,
        "scenarios": scenarios,
    }


def sync_approval_to_supabase(
    region_code: str,
    crop_name: str,
    delta_acres: float,
) -> Any:
    """Optional bridge to commit a planting delta to Supabase regional_ledger RPC."""
    from backend.supabase_store import commit_planting_acres_rpc, get_supabase_client

    sb = get_supabase_client()
    if sb is None:
        return None
    resolved_crop = resolve_ledger_crop_name(sb, region_code, crop_name)
    return commit_planting_acres_rpc(
        sb,
        region_code=region_code,
        crop_name=resolved_crop,
        delta_acres=float(delta_acres),
    )


if __name__ == "__main__":
    import os
    from backend.pipeline import analyze_plot

    place = os.getenv("AGROTRACE_PLACE")
    if place:
        res = analyze_plot(
            {
                "plot_id": os.getenv("AGROTRACE_PLOT_ID", "PLOT-LIVE"),
                "place_name": place,
                "area_acres": float(os.getenv("AGROTRACE_ACRES", "1.0")),
                "budget_inr": float(os.getenv("AGROTRACE_BUDGET", "0")),
                "season": os.getenv("AGROTRACE_SEASON", ""),
            },
            top_n=5,
        )
        print(json.dumps(res["ranked_crops"], indent=2))