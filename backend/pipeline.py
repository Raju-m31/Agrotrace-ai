from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.step1_2_engine import run_step1_2
from backend.step3_ledger import DB, on_approve, rank_crops, simulate


def analyze_plot(
    plot_input: dict[str, Any],
    db: str | Path = DB,
    top_n: int = 3,
) -> dict[str, Any]:
    """Run Steps 1-2 and Step 3 ranking for a plot input dictionary."""
    step1_2_result = run_step1_2(plot_input)
    ranked_crops = rank_crops(step1_2_result, db=db, top_n=top_n)

    constraints = step1_2_result.get("constraints") or {}
    return {
        "plot_id": step1_2_result.get("plot_id", plot_input.get("plot_id", "PLOT-01")),
        "region": step1_2_result.get("region", "Bengaluru Rural"),
        "area_acres": constraints.get("area_acres", plot_input.get("area_acres", 1.0)),
        "budget_inr": constraints.get("budget_inr", plot_input.get("budget_inr", 0)),
        "season": constraints.get("season", plot_input.get("season", "")),
        "coordinates": step1_2_result.get("coordinates"),
        "soil_profile": step1_2_result.get("soil_profile"),
        "weather_climate": step1_2_result.get("weather_climate"),
        "ranked_crops": ranked_crops,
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
) -> dict[str, Any]:
    """Approve a crop selection for a plot and update the regional ledger idempotently."""
    return on_approve(
        crop_id=crop_name,
        plot_id=plot_id,
        region=region,
        area_acres=area_acres,
        db=db,
    )


if __name__ == "__main__":
    import json

    result = analyze_plot({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    print("Ranked crops:")
    print(json.dumps(result["ranked_crops"], indent=2))

    if result["ranked_crops"]:
        top_crop = result["ranked_crops"][0]["crop_name"]
        print(f"\nSimulation for top crop ({top_crop}):")
        print(json.dumps(simulate_crop(result, top_crop), indent=2))