"""Standalone historical assessment; no dependency on host app or backend."""
from __future__ import annotations

import calendar
import math
import sqlite3
from pathlib import Path

import pandas as pd

from .aliases import crop_key, district_key, normalize

PRICE_DB = Path(__file__).resolve().parent / "prices.db"
MIN_RECORDS = 30


def positive(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    except (ValueError, TypeError):
        return None


def load_price_data(db_path=None):
    path = Path(db_path or PRICE_DB).resolve()
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
        data = pd.read_sql_query("SELECT * FROM mandi_prices", connection)
    required = {"state", "district", "market", "commodity", "date", "modal_price"}
    if not required.issubset(data.columns):
        raise ValueError("mandi_prices table is missing required columns.")
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data["modal_price"] = pd.to_numeric(data["modal_price"], errors="coerce")
    data = data.dropna(subset=list(required))
    data = data[data["modal_price"].map(lambda x: positive(x) is not None)].copy()
    for name, fn in (("district", district_key), ("commodity", crop_key), ("state", normalize)):
        data[name + "_key"] = data[name].map(fn)
    # Exact duplicate price observations under old/new spelling aliases count once.
    return data.drop_duplicates(subset=[c for c in data.columns if c not in {"district", "commodity", "state"}])


def pipeline_estimates(record, area_acres):
    """Existing whole-farm estimates; never silently assume a missing cost."""
    if not isinstance(record, dict):
        return None, None, None
    yr = record.get("yield_range_quintals")
    total_yield = positive(yr.get("expected")) if isinstance(yr, dict) else None
    if total_yield is None and positive(area_acres):
        r = record.get("yield_range")
        if isinstance(r, (list, tuple)) and len(r) >= 2:
            lo, hi = positive(r[0]), positive(r[1])
            if lo and hi and lo <= hi:
                total_yield = (lo + hi) / 2 * float(area_acres)
    source = record.get("cost_source")
    cost = positive(record.get("estimated_cost_inr")) if source in {"crop_profile", "user_input", "documented", "actual"} else None
    if cost is None and source in {"crop_profile", "user_input", "documented", "actual"}:
        per_acre = positive(record.get("cost_per_acre"))
        if per_acre and positive(area_acres):
            cost = per_acre * float(area_acres)
    return total_yield, cost, source


def assess(data, crop, district, month, total_yield=None, total_cost=None, state="Karnataka"):
    """Pure calculation, suitable for an existing FastAPI route if desired.

    Yield is total quintals for the farm; cost is total INR for the farm.
    Returns historical median and quartiles, not predictions of future prices.
    """
    month = int(month)
    if not 1 <= month <= 12:
        raise ValueError("Harvest month must be 1–12.")
    total_yield, total_cost = positive(total_yield), positive(total_cost)
    local = data[(data["commodity_key"] == crop_key(crop)) &
                 (data["district_key"] == district_key(district)) &
                 (data["state_key"] == normalize(state))].copy()
    season = local[local["date"].dt.month == month]
    monthly = local.set_index("date")["modal_price"].resample(pd.offsets.MonthEnd()).median().dropna() if len(local) else pd.Series(dtype=float)
    stats = None
    if not season.empty:
        stats = {"low": float(season["modal_price"].quantile(.25)),
                 "typical": float(season["modal_price"].median()),
                 "high": float(season["modal_price"].quantile(.75))}
    latest = None
    if not local.empty:
        day = local["date"].max()
        latest = {"date": day.date().isoformat(), "price": float(local.loc[local["date"].eq(day), "modal_price"].median())}
    costs = total_cost / total_yield if total_cost and total_yield else None
    scenarios = []
    if stats and costs is not None:
        for label, price in stats.items():
            revenue = price * total_yield
            scenarios.append({"Scenario": label.title(), "Price (₹/q)": round(price, 2),
                              "Revenue (₹)": round(revenue, 2), "Cost (₹)": round(total_cost, 2),
                              "Profit (₹)": round(revenue-total_cost, 2)})
    return {"latest": latest, "prices": stats, "local_records": len(local),
            "sample_count": len(season), "markets": season["market"].nunique(),
            "years": season["date"].dt.year.nunique(), "low_confidence": 0 < len(season) < MIN_RECORDS,
            "break_even": costs, "scenarios": scenarios,
            "monthly": [{"month": d.strftime("%Y-%m"), "price": float(p)} for d,p in monthly.items()]}


def render(analysis=None, crops=None, region=None, area_acres=None, *, state=None,
           db_path=None, key_prefix="historical_cost"):
    """Embed in a Streamlit page; existing analysis and crop records are optional."""
    import streamlit as st

    st.subheader("Historical market and cultivation cost assessment")
    try:
        data = load_price_data(db_path)
    except (OSError, ValueError, sqlite3.Error, pd.errors.DatabaseError) as exc:
        st.warning(f"Historical market data unavailable: {exc}")
        return
    analysis = analysis or {}
    state = state or analysis.get("state") or (analysis.get("location") or {}).get("state") or "Karnataka"
    records = {}
    for item in sorted(crops or [], key=lambda x: (x.get("rank") or 9999) if isinstance(x, dict) else 9999):
        name = item if isinstance(item, str) else next((item.get(k) for k in ("crop_name", "crop", "name", "commodity") if item.get(k)), None)
        if name and name not in records:
            records[name] = item
    state_data = data[data["state_key"].eq(normalize(state))]
    names = list(records) or sorted(state_data["commodity"].unique().tolist())
    if not names:
        st.info("No crop records available for the selected state.")
        return
    crop = st.selectbox("Select crop", names, key=key_prefix+"_crop")
    if not region:
        districts = sorted(state_data["district"].unique().tolist())
        if not districts:
            st.info("No districts are available for this state.")
            return
        region = st.selectbox("District", districts, key=key_prefix+"_district")
    if not positive(area_acres):
        area_acres = st.number_input("Farm area (acres)", min_value=0.1, value=1.0, key=key_prefix+"_area")
    month = st.selectbox("Expected harvest month", list(range(1, 13)),
                         index=pd.Timestamp.today().month-1, format_func=lambda n: calendar.month_name[n],
                         key=key_prefix+"_month")
    st.caption(f"{region}, {state} • {float(area_acres):g} acres")
    total_yield, total_cost, cost_source = pipeline_estimates(records.get(crop), area_acres)
    rec = records.get(crop) if isinstance(records.get(crop), dict) else {}
    acres_val = float(positive(area_acres) or 0.0)
    if not positive(total_yield):
        yr = rec.get("yield_range_quintals")
        cand_y = (
            (yr.get("expected") if isinstance(yr, dict) else None)
            or rec.get("expected_quintals")
            or rec.get("expected_yield_quintals")
        )
        if positive(cand_y):
            total_yield = float(cand_y)
    if not positive(total_cost):
        cand_c = rec.get("estimated_cost_inr") or rec.get("total_cost_inr")
        if not positive(cand_c) and positive(rec.get("cost_per_acre_inr")) and acres_val > 0:
            cand_c = float(rec["cost_per_acre_inr"]) * acres_val
        if positive(cand_c):
            total_cost = float(cand_c)
            cost_source = cost_source or "pipeline estimate"
    st.divider()
    st.subheader("1. Historical mandi market prices")
    result = assess(data, crop, region, month, state=state)
    if not result["local_records"]:
        st.warning("No saved historical prices for this crop and district. Other districts are not substituted.")
    elif not result["prices"]:
        st.warning("Harvest-month price data is unavailable for this crop and district.")
    if result["latest"]:
        st.metric("Latest saved daily median", f"₹{result['latest']['price']:,.0f}/quintal")
        st.caption(result["latest"]["date"])
    if result["prices"]:
        cols = st.columns(3)
        for col, name, label in zip(cols, ("low", "typical", "high"), ("25th percentile", "Median", "75th percentile")):
            col.metric(label, f"₹{result['prices'][name]:,.0f}/q")
        st.caption(f"{result['sample_count']} saved price records • {result['markets']} markets • {result['years']} year(s)")
        if result["low_confidence"]:
            st.warning(f"Low confidence: fewer than {MIN_RECORDS} price records.")
    st.divider()
    st.subheader("2. Farm yield and cultivation cost")
    # Missing or untraceable estimates may be entered explicitly by the farmer.
    manual = st.checkbox("Enter my own farm yield and cost", value=total_yield is None or total_cost is None,
                         key=key_prefix+"_manual_"+crop_key(crop))
    if manual:
        total_yield = positive(st.number_input("Expected total yield (quintals)", min_value=0.0,
            value=float(total_yield or 0), key=key_prefix+"_yield_"+crop_key(crop)))
        total_cost = positive(st.number_input("Total cultivation cost (₹)", min_value=0.0,
            value=float(total_cost or 0), key=key_prefix+"_cost_"+crop_key(crop)))
        cost_source = "user-entered estimate"
    a,b = st.columns(2)
    a.metric("Expected total yield", f"{total_yield:,.2f} q" if total_yield else "Unavailable")
    b.metric("Estimated total cost", f"₹{total_cost:,.0f}" if total_cost else "Unavailable")
    if total_cost:
        st.caption(f"Cost source: {cost_source}.")
    result = assess(data, crop, region, month, total_yield, total_cost, state)
    if result["break_even"] is not None:
        st.metric("Break-even mandi price", f"₹{result['break_even']:,.2f}/q")
    st.divider()
    st.subheader("3. Estimated profitability — historical scenarios")
    if result["scenarios"]:
        _scen_df = pd.DataFrame(result["scenarios"])
        st.dataframe(_scen_df, hide_index=True, use_container_width=True)
        if not _scen_df.empty and _scen_df["Price (?/q)"].nunique() == 1:
            _n = result.get("sample_count") or result.get("n_samples") or "recorded"
            st.caption(f"Uniform historical price: all {_n} mandi arrivals for this exact district and harvest month traded at ?{_scen_df['Price (?/q)'].iloc[0]:,.0f}/q.")
    else:
        st.info("Unavailable: matching harvest-month prices, expected yield and documented or user-entered cost are required.")
    st.divider()
    st.subheader("4. Historical price trend")
    if len(result["monthly"]) > 1:
        st.line_chart(pd.DataFrame(result["monthly"]).set_index("month")["price"])
    else:
        st.info("At least two monthly observations are required.")
    st.caption("Historical prices are indicative, not future-price guarantees. Cultivation costs and yields remain estimates.")
