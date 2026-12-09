from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA = BASE_DIR / "data"
DB = DATA / "regional_ledger.db"
SEED_FILE = DATA / "regional_ledger_seed.json"

# Fallback seed rows: (region, crop, planted, capacity, price_per_quintal, cost_per_acre)
DEFAULT_SEED: list[tuple[str, str, float, float, float, float]] = [
    ("demo_region", "tomato", 950, 1000, 1200, 45000),
    ("demo_region", "ragi", 400, 1200, 3800, 15000),
    ("demo_region", "maize", 700, 1000, 2200, 22000),
    ("Bengaluru Rural", "tomato", 880, 1000, 1450, 8500),
    ("Bengaluru Rural", "finger millet (ragi)", 420, 1200, 3850, 4200),
    ("Bengaluru Rural", "french beans", 310, 750, 2900, 6900),
    ("Bengaluru Rural", "maize", 510, 1100, 2250, 6200),
    ("Bengaluru Rural", "onion", 690, 850, 1850, 9500),
    ("Bengaluru Rural", "green chilli", 290, 650, 3200, 9800),
    ("Kalaburagi", "pigeon pea (toor dal)", 940, 1500, 7400, 4800),
    ("Kalaburagi", "bengal gram (chickpea)", 610, 1200, 5650, 4500),
    ("Kalaburagi", "sorghum (jowar)", 480, 1100, 3400, 4000),
    ("Dharwad", "cotton", 720, 1100, 7100, 8200),
    ("Chitradurga", "groundnut", 530, 1050, 6400, 6500),
    ("Dakshina Kannada", "paddy (rice)", 620, 1150, 2650, 9200),
]

DEFAULT_CROP_ECONOMICS: dict[str, tuple[float, float, float]] = {
    # crop_lower: (planted_default, capacity_default, price_per_quintal)
    "tomato": (600, 1000, 1450),
    "finger millet (ragi)": (400, 1200, 3850),
    "ragi": (400, 1200, 3850),
    "french beans": (300, 800, 2900),
    "maize": (500, 1100, 2250),
    "paddy (rice)": (550, 1150, 2650),
    "pigeon pea (toor dal)": (650, 1400, 7400),
    "bengal gram (chickpea)": (450, 1200, 5650),
    "groundnut": (480, 1050, 6400),
    "sorghum (jowar)": (450, 1100, 3400),
    "onion": (600, 900, 1850),
    "green chilli": (280, 700, 3200),
    "cotton": (650, 1100, 7100),
}

CROP_ALIASES: dict[str, list[str]] = {
    "ragi": ["finger millet (ragi)", "finger millet", "ragi"],
    "finger millet": ["finger millet (ragi)", "finger millet", "ragi"],
    "toor dal": ["pigeon pea (toor dal)", "pigeon pea", "red gram", "toor dal"],
    "pigeon pea": ["pigeon pea (toor dal)", "pigeon pea", "red gram", "toor dal"],
    "chickpea": ["bengal gram (chickpea)", "bengal gram", "chana", "chickpea"],
    "bengal gram": ["bengal gram (chickpea)", "bengal gram", "chana", "chickpea"],
    "jowar": ["sorghum (jowar)", "sorghum", "jowar"],
    "sorghum": ["sorghum (jowar)", "sorghum", "jowar"],
    "rice": ["paddy (rice)", "paddy", "rice"],
    "paddy": ["paddy (rice)", "paddy", "rice"],
}


def _load_seed_rows() -> list[tuple[str, str, float, float, float, float]]:
    rows = list(DEFAULT_SEED)
    if SEED_FILE.exists():
        try:
            raw = json.loads(SEED_FILE.read_text(encoding="utf-8"))
            for item in raw:
                region = str(item.get("region", "Bengaluru Rural")).strip()
                crop = str(item.get("crop_name") or item.get("crop") or "").strip().lower()
                if not crop:
                    continue
                planted = float(item.get("planted_acres", item.get("planted", 400)))
                capacity = max(float(item.get("mandi_capacity_acres", item.get("capacity", 1000))), 1.0)
                price = float(item.get("avg_price_per_quintal", item.get("price", 2500)))
                cost = float(item.get("cost_per_acre", item.get("cost", 6500)))
                rows.append((region, crop, planted, capacity, price, cost))
        except Exception:
            pass
    return rows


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
    seed_rows = _load_seed_rows()
    with con:
        con.executemany(
            "INSERT OR IGNORE INTO ledger(region, crop, planted, capacity, price, cost) VALUES(?,?,?,?,?,?)",
            seed_rows,
        )
    return con


def _find_crop(crops: list[dict[str, Any]], crop_name: str) -> dict[str, Any] | None:
    """Match a crop by exact name, alias table, or substring."""
    target = crop_name.strip().lower()
    if not target:
        return None

    # 1. Exact case-insensitive match
    exact = next((c for c in crops if c["crop_name"].strip().lower() == target), None)
    if exact is not None:
        return exact

    # 2. Alias match
    alias_candidates = set(CROP_ALIASES.get(target, []))
    for key, aliases in CROP_ALIASES.items():
        if target in aliases or target == key:
            alias_candidates.add(key)
            alias_candidates.update(aliases)

    if alias_candidates:
        alias_match = next(
            (c for c in crops if c["crop_name"].strip().lower() in alias_candidates),
            None,
        )
        if alias_match is not None:
            return alias_match

    # 3. Substring match (e.g. "ragi" inside "finger millet (ragi)")
    return next((c for c in crops if target in c["crop_name"].strip().lower()), None)


def _ensure_ledger_row(
    con: sqlite3.Connection,
    region: str,
    crop_name: str,
    fallback_cost_per_acre: float = 6500.0,
) -> sqlite3.Row:
    """Return ledger row for (region, crop_name), inserting a clean fallback row if missing."""
    crop = crop_name.strip().lower()
    row = con.execute(
        "SELECT * FROM ledger WHERE region=? AND crop=?",
        (region, crop),
    ).fetchone()
    if row is not None:
        return row

    any_crop_row = con.execute(
        "SELECT capacity, price, cost FROM ledger WHERE crop=? LIMIT 1",
        (crop,),
    ).fetchone()

    if any_crop_row is not None:
        planted = 350.0
        capacity = max(float(any_crop_row["capacity"]), 1.0)
        price = float(any_crop_row["price"])
        cost = float(fallback_cost_per_acre or any_crop_row["cost"])
    else:
        planted, capacity, price = DEFAULT_CROP_ECONOMICS.get(crop, (350.0, 1000.0, 2500.0))
        cost = float(fallback_cost_per_acre or 6500.0)

    with con:
        con.execute(
            "INSERT OR IGNORE INTO ledger(region, crop, planted, capacity, price, cost) VALUES(?,?,?,?,?,?)",
            (region, crop, planted, capacity, price, cost),
        )
    created = con.execute(
        "SELECT * FROM ledger WHERE region=? AND crop=?",
        (region, crop),
    ).fetchone()
    assert created is not None
    return created


def _extract_yield_range(crop_item: dict[str, Any], area_acres: float) -> tuple[float, float]:
    """Return (low_per_acre, high_per_acre) for a crop item."""
    if (
        "yield_range" in crop_item
        and isinstance(crop_item["yield_range"], (list, tuple))
        and len(crop_item["yield_range"]) >= 2
    ):
        return float(crop_item["yield_range"][0]), float(crop_item["yield_range"][1])

    yr = crop_item.get("yield_range_quintals")
    if isinstance(yr, dict):
        safe_area = max(area_acres, 0.1)
        low_pa = float(yr.get("low", 0.0)) / safe_area
        high_pa = float(yr.get("high", yr.get("expected", 0.0))) / safe_area
        return low_pa, high_pa

    return 0.0, 0.0


def _normalize_step2(step2: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Normalize either Raju's run_step1_2() dict or Sohan's legacy step2 dict."""
    if "plot" in step2 and isinstance(step2["plot"], dict):
        plot_raw = step2["plot"]
        area = max(float(plot_raw.get("area_acres", 1.0)), 0.1)
        plot = {
            "plot_id": plot_raw.get("plot_id", "PLOT-01"),
            "region": str(plot_raw.get("region", "Bengaluru Rural")),
            "area_acres": area,
            "budget": float(plot_raw.get("budget", plot_raw.get("budget_inr", 100000))),
        }
        crops_raw = step2.get("crops") or []
    else:
        constraints = step2.get("constraints") or {}
        area = max(float(constraints.get("area_acres", 1.0)), 0.1)
        plot = {
            "plot_id": step2.get("plot_id", "PLOT-01"),
            "region": str(step2.get("region", "Bengaluru Rural")),
            "area_acres": area,
            "budget": float(constraints.get("budget_inr", 100000)),
        }
        crops_raw = step2.get("candidate_crops") or step2.get("crops") or []

    normalized_crops: list[dict[str, Any]] = []
    for c in crops_raw:
        low_pa, high_pa = _extract_yield_range(c, area)
        est_total_cost = c.get("estimated_cost_inr")
        cost_per_acre = (float(est_total_cost) / area) if est_total_cost is not None else None
        normalized_crops.append({
            "crop_name": str(c.get("crop_name", "Unknown")),
            "fit_score": float(c.get("fit_score", 0.5)),
            "yield_range": (low_pa, high_pa),
            "risk_flags": list(c.get("risk_flags") or []),
            "cost_per_acre": cost_per_acre,
        })

    return plot, normalized_crops


def rank_crops(step2: dict[str, Any], db: str | Path = DB, top_n: int = 3) -> list[dict[str, Any]]:
    plot, crops = _normalize_step2(step2)
    region = plot["region"]
    area = plot["area_acres"]
    budget = plot["budget"]

    con = connect(db)
    results: list[dict[str, Any]] = []
    try:
        for c in crops:
            name = c["crop_name"].lower()
            row = _ensure_ledger_row(con, region, name, c.get("cost_per_acre") or 6500.0)

            cost_per_acre = float(c["cost_per_acre"]) if c.get("cost_per_acre") is not None else float(row["cost"])
            cost = cost_per_acre * area
            if cost > budget:
                continue

            pct = 100.0 * (float(row["planted"]) + area) / float(row["capacity"])
            status = "high" if pct >= 90 else "moderate" if pct >= 70 else "low"
            avg_yield = sum(c["yield_range"]) / 2.0
            profit = avg_yield * area * float(row["price"]) - cost

            n = len([f for f in c["risk_flags"] if f != "low_risk"])
            penalty = {"high": 0.2, "moderate": 0.8, "low": 1.0}[status]
            risk = max(0.5, 1.0 - 0.1 * n)
            score = profit * c["fit_score"] * penalty * risk if profit > 0 else profit

            results.append({
                "crop_name": c["crop_name"],
                "expected_return_or_profit": round(profit),
                "saturation_status": status,
                "saturation_pct": round(pct, 1),
                "score": round(score),
                "why_ranked": (
                    f"Fit {c['fit_score']:.0%}, {status} saturation ({pct:.0f}%), "
                    f"{n} risk flag(s), est. profit Rs {profit:,.0f}"
                ),
            })
    finally:
        con.close()

    ranked = sorted(results, key=lambda r: r["score"], reverse=True)[:top_n]
    for position, crop in enumerate(ranked, start=1):
        crop["rank"] = position
    return ranked


def on_approve(crop_id: str, plot_id: str, region: str, area_acres: float, db: str | Path = DB) -> dict[str, Any]:
    """Record an approval once per plot; a new choice replaces the old one."""
    crop = crop_id.strip().lower()
    con = connect(db)
    try:
        with con:
            old = con.execute("SELECT * FROM approvals WHERE plot_id=?", (plot_id,)).fetchone()
            if old:
                con.execute(
                    "UPDATE ledger SET planted = MAX(0, planted - ?) WHERE region=? AND crop=?",
                    (old["acres"], old["region"], old["crop"]),
                )
            _ensure_ledger_row(con, region, crop)
            cur = con.execute(
                "UPDATE ledger SET planted = planted + ? WHERE region=? AND crop=?",
                (area_acres, region, crop),
            )
            if cur.rowcount == 0:
                raise ValueError(f"No ledger entry for {crop} in {region}")
            con.execute(
                "INSERT OR REPLACE INTO approvals VALUES(?,?,?,?)",
                (plot_id, region, crop, area_acres),
            )
            row = con.execute(
                "SELECT planted, capacity FROM ledger WHERE region=? AND crop=?",
                (region, crop),
            ).fetchone()
        return {
            "crop_name": crop,
            "region": region,
            "saturation_pct": round(100.0 * float(row["planted"]) / float(row["capacity"]), 1),
        }
    finally:
        con.close()


def simulate(
    step2: dict[str, Any],
    crop_name: str,
    extra_acres: tuple[float, ...] = (0, 100, 200, 400),
    db: str | Path = DB,
) -> dict[str, Any]:
    plot, crops = _normalize_step2(step2)
    region = plot["region"]
    area = plot["area_acres"]

    crop = _find_crop(crops, crop_name)
    if crop is None:
        raise ValueError(f"Crop '{crop_name}' not found in step2 candidates")

    matched_name_lower = crop["crop_name"].strip().lower()
    con = connect(db)
    try:
        row = _ensure_ledger_row(con, region, matched_name_lower, crop.get("cost_per_acre") or 6500.0)
    finally:
        con.close()

    qty = (sum(crop["yield_range"]) / 2.0) * area
    cost_per_acre = float(crop["cost_per_acre"]) if crop.get("cost_per_acre") is not None else float(row["cost"])
    cost = cost_per_acre * area
    capacity = max(float(row["capacity"]), 1.0)
    planted = float(row["planted"])
    base_price = float(row["price"])

    scenarios = []
    for extra in extra_acres:
        # Assumption: price falls 0.5% per 1% of capacity added, at most 60%
        fall = min(0.6, 0.5 * float(extra) / capacity)
        price = base_price * (1.0 - fall)
        scenarios.append({
            "extra_acres": extra,
            "saturation_pct": round(100.0 * (planted + area + float(extra)) / capacity, 1),
            "price": round(price),
            "profit": round(qty * price - cost),
        })

    break_even_price = round(cost / qty) if qty > 0 else 0
    return {
        "crop_name": crop["crop_name"],
        "break_even_price": break_even_price,
        "scenarios": scenarios,
    }


if __name__ == "__main__":
    from backend.step1_2_engine import run_step1_2

    sample_file = DATA / "sample_step2_output.json"
    if sample_file.exists():
        sample = json.loads(sample_file.read_text(encoding="utf-8"))
        print("Legacy sample output:")
        print(json.dumps(rank_crops(sample), indent=2))

    live_s12 = run_step1_2({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    print("\nLive Step 1-2 -> Step 3 ranked output:")
    print(json.dumps(rank_crops(live_s12), indent=2))