"""Agnes AI: transparent, rule-based crop trade-off explanations.

This safe baseline uses only values present in the recommendation payload.
It does not claim to be an LLM or invent live market/weather information.
"""
from __future__ import annotations


def explain_crop(crop: dict, context: dict) -> dict:
    name = crop.get("crop_name", "Selected crop")
    score = crop.get("fit_score")
    cost = crop.get("estimated_cost_inr")
    budget = (context.get("constraints") or {}).get("budget_inr")
    water = (context.get("constraints") or {}).get("water_availability", "unspecified")
    risks = crop.get("risk_reasons") or []
    flags = crop.get("risk_flags") or []

    positives = []
    cautions = []
    if score is not None:
        positives.append(f"The supplied suitability score is {float(score) * 100:.0f}%. Treat this as a model estimate, not a guaranteed outcome.")
    if cost is not None and budget is not None:
        if float(cost) <= float(budget):
            positives.append(f"The estimated cost (₹{float(cost):,.0f}) is within the entered budget (₹{float(budget):,.0f}).")
        else:
            cautions.append(f"The estimated cost (₹{float(cost):,.0f}) is above the entered budget (₹{float(budget):,.0f}).")
    if water == "low":
        cautions.append("Water availability is marked low. Confirm the crop's irrigation requirement before approval.")
    if risks:
        cautions.extend(str(item) for item in risks)
    elif flags and "low_risk" not in flags:
        cautions.append("The model supplied risk flags: " + ", ".join(map(str, flags)) + ".")
    if not positives:
        positives.append("Review the supplied soil, climate and crop-fit details before making a decision.")
    if not cautions:
        cautions.append("No additional risk explanation was supplied in this sample record; this does not mean the crop is risk-free.")

    return {
        "title": f"Why consider {name}?",
        "positives": positives,
        "cautions": cautions,
        "disclaimer": "Agnes is a decision-support explainer. Verify local agronomy advice, input prices, water access and market conditions before sowing.",
    }


def explain_recommendations(crops: list[dict], context: dict) -> list[dict]:
    return [{"crop_name": c.get("crop_name", "Crop"), **explain_crop(c, context)} for c in crops]
