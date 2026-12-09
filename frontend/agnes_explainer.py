from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

# Load .env variables from project root without extra dependencies
_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
if _ENV_PATH.exists():
    for _line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

AGNES_BASE_URL = os.getenv("AGNES_BASE_URL", "https://apihub.agnes-ai.com/v1").rstrip("/")
AGNES_MODEL = os.getenv("AGNES_MODEL", "agnes-3.0-flash")


def _rule_based_explain(
    analysis: dict[str, Any],
    crop_row: dict[str, Any],
    simulation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic fallback explanation engine using soil, weather, and ledger data."""
    crop_name = crop_row.get("crop_name", "Selected Crop")
    rank = crop_row.get("rank", 1)
    profit = crop_row.get("expected_return_or_profit", 0)
    sat_pct = float(crop_row.get("saturation_pct", 0.0))
    sat_status = str(crop_row.get("saturation_status", "low")).lower()
    region = analysis.get("region", "the region")
    season = analysis.get("season", "current")
    area = analysis.get("area_acres", 1.0)

    weather = analysis.get("weather_climate") or {}
    soil = analysis.get("soil_profile") or {}
    temp_c = weather.get("avg_temp_c") or weather.get("temperature_c")
    rainfall_mm = weather.get("rainfall_mm") or weather.get("seasonal_rainfall_mm")
    soil_type = soil.get("soil_type", "local soil")

    if sat_status == "high" or sat_pct >= 90:
        confidence = "High Market Risk"
        market_warning = (
            f"Regional mandi saturation in {region} is {sat_pct:.0f}% (oversupplied). "
            "Planting more acres carries strong downward price pressure."
        )
    elif sat_status == "moderate" or sat_pct >= 70:
        confidence = "Moderate — Watch Supply"
        market_warning = (
            f"Regional saturation in {region} is {sat_pct:.0f}%. "
            "Returns look viable now, but monitor nearby sowing before scaling acreage."
        )
    else:
        confidence = "High Confidence"
        market_warning = (
            f"Low regional saturation ({sat_pct:.0f}%) in {region} gives healthy "
            "mandi absorption with minimal oversupply price drop."
        )

    summary_reason = (
        f"Ranked #{rank} for {area} acres in {region} ({season} season): {crop_name} "
        f"matches {soil_type} conditions and projects an estimated net profit of Rs {profit:,} "
        f"at {sat_pct:.0f}% regional saturation."
    )

    tips: list[str] = []
    if temp_c is not None:
        if float(temp_c) >= 34:
            tips.append(f"High temperature alert ({temp_c}°C): schedule early-morning irrigation and mulching.")
        elif float(temp_c) <= 14:
            tips.append(f"Cool temperature alert ({temp_c}°C): avoid late sowing to protect germination.")
        else:
            tips.append(f"Current temperature ({temp_c}°C) sits within an optimal growth window.")

    if rainfall_mm is not None:
        if float(rainfall_mm) < 40:
            tips.append(f"Low expected rainfall ({rainfall_mm} mm): plan drip or supplemental irrigation.")
        else:
            tips.append(f"Expected rainfall ({rainfall_mm} mm) supports moisture needs; ensure field drainage.")

    if simulation and simulation.get("scenarios"):
        break_even = simulation.get("break_even_price", 0)
        worst = simulation["scenarios"][-1]
        tips.append(
            f"Break-even price is Rs {break_even:,}/quintal. Even if regional acreage jumps by "
            f"+{worst['extra_acres']} acres ({worst['saturation_pct']}% saturation), "
            f"projected profit is Rs {worst['profit']:,}."
        )

    if not tips:
        tips.append("Follow recommended seed treatment and split fertilizer application for best yield.")

    return {
        "crop_name": crop_name,
        "confidence_label": confidence,
        "summary_reason": summary_reason,
        "market_warning": market_warning,
        "agronomic_tips": tips,
        "source": "rule_based",
    }


def _try_agnes_polish(base_explanation: dict[str, Any], analysis: dict[str, Any]) -> dict[str, Any]:
    """Polish summary_reason via Agnes AI API if AGNES_API_KEY is configured."""
    api_key = os.getenv("AGNES_API_KEY", "").strip()
    if not api_key:
        return base_explanation

    prompt = (
        "You are Agnes Explainer AI, an agricultural advisor for farmers in Karnataka. "
        "Rewrite this crop recommendation into 2 crisp, practical sentences without inventing "
        "or changing any numbers:\n"
        f"Region: {analysis.get('region')}, Season: {analysis.get('season')}\n"
        f"Summary: {base_explanation['summary_reason']}\n"
        f"Market Warning: {base_explanation['market_warning']}"
    )

    payload = {
        "model": AGNES_MODEL,
        "messages": [
            {"role": "system", "content": "Be concise, practical, and accurate to the provided data."},
            {"role": "user", "content": prompt},
        ],
    }

    req = urllib.request.Request(
        f"{AGNES_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            if isinstance(content, list):
                text = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                ).strip()
            else:
                text = str(content).strip()

            if text:
                base_explanation["summary_reason"] = text
                base_explanation["source"] = f"agnes_ai:{AGNES_MODEL}"
    except Exception:
        pass

    return base_explanation


def explain_crop(
    analysis: dict[str, Any],
    crop_row: dict[str, Any],
    simulation: dict[str, Any] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Main Step 4 entry point for a single ranked crop."""
    result = _rule_based_explain(analysis, crop_row, simulation)
    if use_llm:
        result = _try_agnes_polish(result, analysis)
    return result


def explain_all_ranked(
    analysis: dict[str, Any],
    simulations_by_crop: dict[str, dict[str, Any]] | None = None,
    use_llm: bool = True,
) -> list[dict[str, Any]]:
    """Explain all ranked crops returned by backend.pipeline.analyze_plot()."""
    sims = simulations_by_crop or {}
    return [
        explain_crop(
            analysis=analysis,
            crop_row=crop,
            simulation=sims.get(crop["crop_name"]),
            use_llm=use_llm,
        )
        for crop in analysis.get("ranked_crops", [])
    ]


if __name__ == "__main__":
    from backend.pipeline import analyze_plot, simulate_crop

    sample_analysis = analyze_plot({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    top = sample_analysis["ranked_crops"][0]
    sim = simulate_crop(sample_analysis, top["crop_name"])
    print(json.dumps(explain_crop(sample_analysis, top, sim, use_llm=True), indent=2))