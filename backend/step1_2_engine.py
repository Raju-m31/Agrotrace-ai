"""Raju: Step 1 (Plot, Weather/Climate, Limits, AgroPad concept) & Step 2 (ML Fit & Risk Flags)."""
from __future__ import annotations

from typing import Any

from backend.step1_2_helpers import (
    build_and_score_crops,
    fetch_weather_climate,
    resolve_plot_and_soil,
)


def run_step1_2(plot_input: dict[str, Any]) -> dict[str, Any]:
    """Run Steps 1 & 2 for any coordinates, place name, or preset and return scored crops."""
    resolved = resolve_plot_and_soil(plot_input)
    weather = fetch_weather_climate(
        resolved["coordinates"]["lat"],
        resolved["coordinates"]["lon"],
    )

    constraints = {
        "area_acres": float(plot_input.get("area_acres", 4.5)),
        "water_availability": plot_input.get("water_availability", "medium"),
        "budget_inr": int(plot_input.get("budget_inr", 45000)),
        "season": plot_input.get("season", "Rabi"),
    }

    candidate_crops = build_and_score_crops(
        constraints=constraints,
        soil_profile=resolved["soil_profile"],
        weather=weather,
    )

    return {
        "plot_id": resolved["plot_id"],
        "region": resolved["region"],
        "coordinates": resolved["coordinates"],
        "constraints": constraints,
        "soil_profile": resolved["soil_profile"],
        "weather_climate": {
            "avg_temp_c": weather["avg_temp_c"],
            "max_temp_7d_c": weather["max_temp_7d_c"],
            "forecast_rain_mm": weather["forecast_rain_mm"],
            "climate_flags": weather["climate_flags"],
        },
        "agropad_note": {
            "status": "conceptual_future_device",
            "description": "Future handheld field unit/probe schema ready to push soil NPK & moisture directly into Step 1.",
        },
        "candidate_crops": candidate_crops,
    }


if __name__ == "__main__":
    sample_test = run_step1_2({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    print(sample_test["region"], sample_test["coordinates"])
    for c in sample_test["candidate_crops"]:
        print(f" - {c['crop_name']}: fit={c['fit_score']} | yield={c['yield_range_quintals']['expected']}q | risks={c['risk_flags']}")