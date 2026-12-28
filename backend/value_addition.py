from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from backend.live_market import fetch_live_mandi_price
from backend.step3_ledger import DB, connect

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

SUBPRODUCT_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "palak": [
        {"subproduct": "Washed Retail Bundles", "shelf_life": "3-5 days", "price_mult": 1.25, "cost_mult": 1.08, "capacity_q": 250.0, "notes": "Pre-cut chilled packs for quick-commerce and supermarkets."},
        {"subproduct": "Blanched Puree Blocks", "shelf_life": "180 days", "price_mult": 1.45, "cost_mult": 1.22, "capacity_q": 180.0, "notes": "Frozen IQF/slab puree for HoReCa kitchens."},
    ],
    "methi": [
        {"subproduct": "Trimmed Bunches", "shelf_life": "4-6 days", "price_mult": 1.22, "cost_mult": 1.06, "capacity_q": 220.0, "notes": "Sorted leaf bunches with lower mandi rejection."},
        {"subproduct": "Kasuri Methi (Dehydrated)", "shelf_life": "240 days", "price_mult": 1.65, "cost_mult": 1.30, "capacity_q": 120.0, "notes": "Shade/tray dried leaves for spice packers."},
    ],
    "coriander": [
        {"subproduct": "Root-On Chilled Packs", "shelf_life": "5-7 days", "price_mult": 1.24, "cost_mult": 1.07, "capacity_q": 240.0, "notes": "Reduces wilting in transit."},
        {"subproduct": "Freeze-Dried / Herb Paste", "shelf_life": "180 days", "price_mult": 1.55, "cost_mult": 1.28, "capacity_q": 140.0, "notes": "Absorbs surplus during peak arrivals."},
    ],
    "amaranth": [
        {"subproduct": "Graded Leaf Packs", "shelf_life": "3-4 days", "price_mult": 1.20, "cost_mult": 1.06, "capacity_q": 260.0, "notes": "Tender shoots for local urban mandis."},
        {"subproduct": "Dehydrated Greens Flakes", "shelf_life": "210 days", "price_mult": 1.48, "cost_mult": 1.24, "capacity_q": 130.0, "notes": "Long-shelf-life millet/grain blend ingredient."},
    ],
    "maize": [
        {"subproduct": "Silage / Cattle Feed Bales", "shelf_life": "120 days", "price_mult": 1.22, "cost_mult": 1.10, "capacity_q": 600.0, "notes": "Dairy cooperative offtake."},
        {"subproduct": "Graded Grit / Poultry Meal", "shelf_life": "90 days", "price_mult": 1.18, "cost_mult": 1.08, "capacity_q": 500.0, "notes": "Feed-mill supply contract."},
    ],
    "paddy": [
        {"subproduct": "Custom-Milled Rice", "shelf_life": "240 days", "price_mult": 1.28, "cost_mult": 1.12, "capacity_q": 800.0, "notes": "FPO hulling + graded bags."},
        {"subproduct": "Rice Bran / Husk Briquettes", "shelf_life": "180 days", "price_mult": 1.12, "cost_mult": 1.04, "capacity_q": 400.0, "notes": "By-product recovery."},
    ],
    "tomato": [
        {"subproduct": "Crushed Puree / Pulp", "shelf_life": "180 days", "price_mult": 1.38, "cost_mult": 1.18, "capacity_q": 450.0, "notes": "Buffers sharp fresh-market gluts."},
    ],
    "onion": [
        {"subproduct": "Mesh-Bag Grading & Curing", "shelf_life": "75 days", "price_mult": 1.20, "cost_mult": 1.07, "capacity_q": 550.0, "notes": "Reduces storage shrinkage."},
    ],
}

DEFAULT_TEMPLATES: list[dict[str, Any]] = [
    {"subproduct": "Graded & Moisture-Cleaned Lots", "shelf_life": "60 days", "price_mult": 1.15, "cost_mult": 1.06, "capacity_q": 500.0, "notes": "e-NAM / FPO lot aggregation."},
    {"subproduct": "Dehydrated / Powdered Form", "shelf_life": "180 days", "price_mult": 1.32, "cost_mult": 1.18, "capacity_q": 250.0, "notes": "Processor-linked secondary channel."},
]


def _norm_key(name: str | None) -> str:
    base = (name or "").split("(")[0].split("/")[0]
    return "".join(ch for ch in base.strip().lower() if ch.isalnum())


def _ensure_table(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS subproduct_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            region TEXT NOT NULL,
            crop_name TEXT NOT NULL,
            subproduct TEXT NOT NULL,
            committed_quintals REAL NOT NULL DEFAULT 0.0,
            capacity_quintals REAL NOT NULL DEFAULT 300.0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(region, crop_name, subproduct)
        )
        """
    )
    con.commit()


def _templates_for_crop(crop_name: str) -> list[dict[str, Any]]:
    key = _norm_key(crop_name)
    for k, rows in SUBPRODUCT_TEMPLATES.items():
        if k in key or key in k:
            return rows
    return DEFAULT_TEMPLATES


def get_subproduct_recommendations(
    crop: dict[str, Any],
    region: str,
    state: str | None = None,
    db: str | Path = DB,
) -> list[dict[str, Any]]:
    crop_name = str(crop.get("crop_name") or "Crop")
    est_cost = float(crop.get("estimated_cost_inr") or 20000.0)
    raw_profit = float(crop.get("expected_return_or_profit") or 0.0)
    yr = crop.get("yield_range_quintals") or {}
    exp_q = max(float(yr.get("expected") or crop.get("expected_quintals") or 25.0), 1.0)

    price_q = float(crop.get("live_price_per_quintal_inr") or 0.0)
    if price_q <= 0.0:
        price_q = float(fetch_live_mandi_price(crop_name, state=state or "Karnataka", db=db).get("modal_price_inr_q") or 2000.0)

    base_rev = price_q * exp_q
    templates = _templates_for_crop(crop_name)

    con = connect(db)
    try:
        _ensure_table(con)
        rows = con.execute(
            "SELECT subproduct, committed_quintals, capacity_quintals FROM subproduct_ledger WHERE LOWER(region)=LOWER(?) AND LOWER(crop_name)=LOWER(?)",
            (region, crop_name),
        ).fetchall()
        by_sub = {str(r["subproduct"]).lower(): r for r in rows}

        out: list[dict[str, Any]] = []
        for tpl in templates:
            sub_name = tpl["subproduct"]
            rec = by_sub.get(sub_name.lower())
            cap_q = max(float(rec["capacity_quintals"] if rec else tpl["capacity_q"]), 1.0)
            used_q = float(rec["committed_quintals"] if rec else 0.0)
            sat_pct = round((used_q / cap_q) * 100.0, 1)

            if sat_pct >= 85.0:
                clash_status = "Clash Risk"
            elif sat_pct >= 60.0:
                clash_status = "Tight"
            else:
                clash_status = "Open"

            va_profit = round((base_rev * float(tpl["price_mult"])) - (est_cost * float(tpl["cost_mult"])))
            extra_gain = round(va_profit - raw_profit)
            out.append(
                {
                    "subproduct": sub_name,
                    "shelf_life": tpl["shelf_life"],
                    "saturation_pct": sat_pct,
                    "clash_status": clash_status,
                    "est_value_added_profit": va_profit,
                    "extra_profit_vs_raw": extra_gain,
                    "notes": tpl["notes"],
                }
            )
        return out
    finally:
        con.close()


def commit_subproduct_plan(
    region: str,
    crop_name: str,
    subproduct: str,
    quintals: float,
    state: str | None = None,
    db: str | Path = DB,
) -> dict[str, Any]:
    _ = state
    q_add = max(float(quintals or 0.0), 0.0)
    tpl = next((t for t in _templates_for_crop(crop_name) if t["subproduct"] == subproduct), None)
    default_cap = float(tpl["capacity_q"]) if tpl else 300.0

    con = connect(db)
    try:
        _ensure_table(con)
        row = con.execute(
            "SELECT id, committed_quintals, capacity_quintals FROM subproduct_ledger WHERE LOWER(region)=LOWER(?) AND LOWER(crop_name)=LOWER(?) AND LOWER(subproduct)=LOWER(?)",
            (region, crop_name, subproduct),
        ).fetchone()
        if row:
            new_q = float(row["committed_quintals"] or 0.0) + q_add
            cap_q = max(float(row["capacity_quintals"] or default_cap), 1.0)
            con.execute(
                "UPDATE subproduct_ledger SET committed_quintals=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (new_q, row["id"]),
            )
        else:
            new_q = q_add
            cap_q = default_cap
            con.execute(
                "INSERT INTO subproduct_ledger (region, crop_name, subproduct, committed_quintals, capacity_quintals) VALUES (?, ?, ?, ?, ?)",
                (region, crop_name, subproduct, new_q, cap_q),
            )
        con.commit()
        sat_pct = round((new_q / cap_q) * 100.0, 1)
        return {
            "region": region,
            "crop_name": crop_name,
            "subproduct": subproduct,
            "committed_quintals": round(new_q, 1),
            "capacity_quintals": round(cap_q, 1),
            "saturation_pct": sat_pct,
        }
    finally:
        con.close()


def build_final_verdict(
    crops: list[dict[str, Any]],
    ranked_crops: list[dict[str, Any]],
    plan: dict[str, Any],
    region: str,
    state: str | None = None,
    weather: dict[str, Any] | None = None,
) -> dict[str, Any]:
    budget = float(plan.get("budget") or 0.0)
    pool = ranked_crops or crops

    viable = [c for c in pool if budget <= 0 or float(c.get("estimated_cost_inr") or 0.0) <= budget]
    best = viable[0] if viable else (pool[0] if pool else None)
    subproducts = get_subproduct_recommendations(best, region, state=state) if best else []

    suggestions: list[str] = []
    if weather:
        for flag in weather.get("climate_flags") or []:
            suggestions.append(f"Weather alert ({region}): {str(flag).replace('_', ' ')}.")
    if best and float(best.get("saturation_pct") or 0.0) >= 75.0:
        suggestions.append(f"{best['crop_name']} is nearing regional saturation; split acreage or lock FPO buyers.")
    if best and str(best.get("perishability") or "").lower() == "high":
        suggestions.append("High-perishability crop: schedule harvest/dispatch windows before peak mandi arrivals.")

    return {
        "what_should_be_grown": best,
        "what_can_be_grown": viable[:4],
        "what_can_be_done": subproducts,
        "other_suggestions": suggestions,
    }


def save_verdict_snapshot(verdict_obj: dict[str, Any], out_path: Path | None = None) -> Path:
    target = out_path or (DATA / "last_verdict.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(verdict_obj, indent=2), encoding="utf-8")
    return target