from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.step1_2_engine import run_step1_2
from backend.step3_ledger import DB, on_approve, rank_crops, simulate


def _norm_key(value: str | None) -> str:
    cleaned = re.sub(r"\([^)]*\)", " ", (value or "").strip().lower())
    cleaned = cleaned.split("/", 1)[0]
    return re.sub(r"[^a-z0-9]+", "", cleaned)


def _dedupe_ranked(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key = row.get("canonical_key") or _norm_key(row.get("crop_name"))
        if not key:
            continue
        existing = seen.get(key)
        if existing is None:
            seen[key] = row
            continue
        existing_price = existing.get("live_price_per_quintal_inr")
        cand_price = row.get("live_price_per_quintal_inr")
        if existing_price is None and cand_price is not None:
            seen[key] = row
            continue
        existing_score = existing.get("overall_score_pct")
        cand_score = row.get("overall_score_pct")
        if existing_score is None and cand_score is not None:
            seen[key] = row
    return list(seen.values())


def _bucket_crops(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    buckets: dict[str, list[dict[str, Any]]] = {
        "actionable": [],
        "needs_calibration": [],
        "no_live_quote": [],
    }
    for row in rows:
        tier = row.get("decision_tier")
        if tier in buckets:
            buckets[tier].append(row)
        elif row.get("live_price_per_quintal_inr") is not None:
            buckets["needs_calibration"].append(row)
        else:
            buckets["no_live_quote"].append(row)
    return buckets


def analyze_plot(
    plot_input: dict[str, Any],
    db: str | Path = DB,
    top_n: int = 3,
    include_all_crops: bool = True,
) -> dict[str, Any]:
    """Run Steps 1-2 and Step 3 ranking for a plot input dictionary."""
    step1_2_result = run_step1_2(plot_input)
    ranked_crops = rank_crops(step1_2_result, db=db, top_n=top_n)

    raw_candidates = (
        step1_2_result.get("ranked_crops")
        or step1_2_result.get("crops")
        or ranked_crops
    )
    deduped_all = _dedupe_ranked(raw_candidates)
    buckets = _bucket_crops(deduped_all)

    constraints = step1_2_result.get("constraints") or {}
    location = step1_2_result.get("location") or {}
    mandi_prices = step1_2_result.get("mandi_prices") or {}

    return {
        "plot_id": step1_2_result.get("plot_id", plot_input.get("plot_id", "PLOT-01")),
        "region": step1_2_result.get("region", "Bengaluru Rural"),
        "region_code": step1_2_result.get("region_code") or location.get("region_code"),
        "area_acres": constraints.get("area_acres", plot_input.get("area_acres", 1.0)),
        "budget_inr": constraints.get("budget_inr", plot_input.get("budget_inr", 0)),
        "season": constraints.get("season", plot_input.get("season", "")),
        "coordinates": step1_2_result.get("coordinates"),
        "soil_profile": step1_2_result.get("soil_profile"),
        "weather_climate": step1_2_result.get("weather_climate"),
        "step1_discovered_count": len(mandi_prices),
        "total_crops_evaluated": len(deduped_all),
        "counts": {k: len(v) for k, v in buckets.items()},
        "buckets": buckets,
        "ranked_crops": ranked_crops,
        "full_ranked_crops": deduped_all if include_all_crops else ranked_crops,
        "step1_2": step1_2_result,
    }


def simulate_crop(
    pipeline_or_step2: dict[str, Any],
    crop_name: str,
    extra_acres: tuple[float, ...] = (0, 100, 200, 400),
    db: str | Path = DB,
) -> dict[str, Any]:
    """Run saturation/price/profit simulation from either analyze_plot() or run_step1_2() output."""
    step2_payload = pipeline_or_step2.get("step1_2", pipeline_or_step2)
    return simulate(step2_payload, crop_name=crop_name, extra_acres=extra_acres, db=db)


def approve_crop(
    crop_name: str,
    plot_id: str,
    region: str,
    area_acres: float,
    db: str | Path = DB,
    sync_supabase: bool = False,
    region_code: str | None = None,
) -> dict[str, Any]:
    """Approve a crop selection for a plot and update the regional ledger idempotently."""
    ledger_result = on_approve(
        crop_id=crop_name,
        plot_id=plot_id,
        region=region,
        area_acres=area_acres,
        db=db,
    )
    if sync_supabase:
        from backend.supabase_store import commit_planting_acres_rpc, get_supabase_client

        sb = get_supabase_client()
        target_region = region_code or region
        if sb is not None and target_region:
            rpc_rows = commit_planting_acres_rpc(
                sb,
                region_code=target_region,
                crop_name=crop_name,
                delta_acres=float(area_acres),
            )
            ledger_result = {
                "sqlite_ledger": ledger_result,
                "supabase_rpc": rpc_rows,
            }
    return ledger_result


if __name__ == "__main__":
    import json

    result = analyze_plot({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    print(
        f"Region={result['region']} ({result['region_code']}) | "
        f"Step1={result['step1_discovered_count']} | "
        f"Total={result['total_crops_evaluated']} | "
        f"Counts={result['counts']}"
    )
    print("Top ranked crops:")
    print(json.dumps(result["ranked_crops"], indent=2))

    if result["ranked_crops"]:
        top_crop = result["ranked_crops"][0]["crop_name"]
        print(f"\nSimulation for top crop ({top_crop}):")
        print(json.dumps(simulate_crop(result, top_crop), indent=2))