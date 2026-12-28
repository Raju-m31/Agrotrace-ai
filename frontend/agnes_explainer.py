"""Agnes AI: transparent crop trade-off explanations with optional simulation context."""
from __future__ import annotations

from typing import Any


def explain_crop(
    crop_or_analysis: dict[str, Any],
    context_or_crop: dict[str, Any],
    simulation: dict[str, Any] | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """
    Supports both:
      - explain_crop(crop, context)
      - explain_crop(analysis, crop, sim, use_llm=...)
    """
    if "crop_name" in context_or_crop or "ranked_crops" in crop_or_analysis:
        analysis = crop_or_analysis
        crop = context_or_crop
        context: dict[str, Any] = {
            "constraints": analysis.get("constraints") or {},
            "weather": analysis.get("weather_climate") or {},
            "simulation": simulation,
        }
    else:
        crop = crop_or_analysis
        context = context_or_crop
        if simulation is not None:
            context = {**context, "simulation": simulation}

    name = str(crop.get("crop_name") or "Selected crop")
    score = crop.get("ml_fit_score") if crop.get("ml_fit_score") is not None else crop.get("fit_score")
    cost = crop.get("estimated_cost_inr")
    profit = crop.get("expected_return_or_profit")
    sat_pct = crop.get("saturation_pct")
    live_price = crop.get("live_price_per_quintal_inr")
    constraints = context.get("constraints") or {}
    budget = constraints.get("budget_inr")
    water = str(constraints.get("water_availability") or "unspecified").lower()
    risks = crop.get("risk_reasons") or []
    flags = [f for f in (crop.get("risk_flags") or []) if f != "low_risk"]
    model_name = str(crop.get("fit_model") or "xgboost").upper()
    sim = context.get("simulation") or simulation

    positives: list[str] = []
    cautions: list[str] = []

    if score is not None:
        positives.append(
            f"{model_name} suitability score is {float(score) * 100:.0f}% (model estimate, not a guaranteed yield)."
        )

    if profit is not None:
        if float(profit) > 0:
            positives.append(f"Projected net profit is ₹{float(profit):,.0f} at current mandi rates.")
        else:
            cautions.append(f"Projected net return is negative (₹{float(profit):,.0f}) under current costs and price.")

    if live_price is not None:
        positives.append(f"Observed mandi modal price is ₹{float(live_price):,.0f}/quintal.")

    if cost is not None and budget is not None and float(budget) > 0:
        if float(cost) <= float(budget):
            positives.append(
                f"Estimated input cost (₹{float(cost):,.0f}) fits within your budget (₹{float(budget):,.0f})."
            )
        else:
            cautions.append(
                f"Estimated input cost (₹{float(cost):,.0f}) exceeds your budget (₹{float(budget):,.0f})."
            )

    if sat_pct is not None:
        sat_val = float(sat_pct)
        if sat_val >= 80.0:
            cautions.append(
                f"High regional saturation ({sat_val:.1f}% of capacity planted) — oversupply could depress local mandi prices."
            )
        elif sat_val >= 50.0:
            cautions.append(
                f"Moderate regional saturation ({sat_val:.1f}% of capacity planted); watch neighboring acreage."
            )
        else:
            positives.append(f"Low regional saturation ({sat_val:.1f}%), leaving healthy local market headroom.")

    if sim and sim.get("break_even_price") is not None:
        positives.append(f"Estimated break-even mandi price is ₹{sim['break_even_price']}/quintal.")

    if water == "low":
        cautions.append("Water availability is marked low. Confirm irrigation access before approving.")

    if risks:
        cautions.extend(str(item) for item in risks)
    elif flags:
        cautions.append("Risk flags: " + ", ".join(map(str, flags)) + ".")

    if not positives:
        positives.append("Review soil, climate, and crop-fit details before making a decision.")
    if not cautions:
        cautions.append("No extra risk flags in this record; verify local agronomy and mandi conditions before sowing.")

    return {
        "title": f"Why consider {name}?",
        "positives": positives,
        "cautions": cautions,
        "disclaimer": "Agnes is a decision-support explainer. Verify local agronomy advice, input prices, water access, and market conditions before sowing.",
    }


def explain_recommendations(crops: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"crop_name": c.get("crop_name", "Crop"), **explain_crop(c, context)} for c in crops]


from backend.value_addition import get_subproduct_recommendations


def build_agnes_full_playbook(
    crop: dict,
    plan: dict,
    region: str,
    state: str | None = None,
    weather: dict | None = None,
    simulation: dict | None = None,
) -> str:
    crop_name = str(crop.get("crop_name") or "this crop")
    area = float(plan.get("area") or 1.0)
    budget = float(plan.get("budget") or 0.0)
    season = str(plan.get("season") or "current")
    water = str(plan.get("water") or "medium")

    fit_pct = float(crop.get("fit_score") or 0.0) * 100.0
    est_cost = float(crop.get("estimated_cost_inr") or 0.0)
    raw_profit = crop.get("expected_return_or_profit")
    sat_pct = crop.get("saturation_pct")

    yr = crop.get("yield_range_quintals") or {}
    exp_q = yr.get("expected") or crop.get("expected_quintals")
    yield_txt = f"~{float(exp_q):.1f} quintals" if exp_q is not None else "expected yield"

    subproducts = get_subproduct_recommendations(crop, region, state=state)

    lines = [
        f"### Farm-to-Market Playbook: **{crop_name}** ({region})",
        "",
        "**1. Grow Fit**",
        f"- **{fit_pct:.0f}%** fit for **{area:g} acres** ({season}, {water} water) · Est. cost **₹{est_cost:,.0f}** vs. budget **₹{budget:,.0f}**.",
        f"- Regional sowing saturation: **{f'{float(sat_pct):.1f}%' if sat_pct is not None else 'Low / Open'}** · Expected output: {yield_txt}.",
        "",
        "**2. Option A — Sell Fresh to Mandi**",
    ]
    if raw_profit is not None:
        lines.append(f"- Estimated net profit: **₹{float(raw_profit):,.0f}**.")
    if simulation and simulation.get("break_even_price"):
        lines.append(f"- Break-even floor: **₹{simulation['break_even_price']}/quintal**.")

    lines.append("")
    lines.append("**3. Option B — Sub-Products (Regional Clash-Checked)**")
    for i, sp in enumerate(subproducts, start=1):
        gain = float(sp["extra_profit_vs_raw"])
        gain_txt = f"+₹{gain:,.0f} vs. raw" if gain >= 0 else f"-₹{abs(gain):,.0f} vs. raw"
        lines.append(
            f"{i}. **{sp['subproduct']}** — **{sp['clash_status']}** ({sp['saturation_pct']:.0f}% used) · "
            f"Shelf life: {sp['shelf_life']} · Est. profit: **₹{float(sp['est_value_added_profit']):,.0f}** ({gain_txt})"
        )

    lines.extend([
        "",
        "**4. Action Move**",
        "- Sell graded fresh lots while above break-even; reserve open sub-product slots via FPO/cluster pooling if arrivals spike.",
    ])
    return "\n".join(lines)