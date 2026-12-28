from __future__ import annotations

import json
import os
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

try:
    from backend.step3_ledger import DB
except Exception:
    DB = Path(__file__).resolve().parents[1] / "data" / "ledger.db"

AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"

LEAFY_BENCHMARKS_INR_Q: Dict[str, tuple[float, float]] = {
    "coriander": (3600.0, 12.0),
    "corianderleaves": (3600.0, 12.0),
    "palak": (2200.0, 10.0),
    "spinach": (2200.0, 10.0),
    "methi": (2800.0, 10.0),
    "fenugreek": (2800.0, 10.0),
    "amaranth": (2000.0, 9.0),
    "amaranthus": (2000.0, 9.0),
    "mint": (4000.0, 15.0),
    "pudina": (4000.0, 15.0),
}

FALLBACK_PRICES_INR_Q: Dict[str, float] = {
    "onion": 2450.0,
    "tomato": 2100.0,
    "potato": 1950.0,
    "garlic": 8800.0,
    "greenchilli": 4200.0,
    "pomegranate": 6800.0,
    "banana": 2600.0,
    "coconut": 3100.0,
    "paddy": 3100.0,
    "ragi": 3400.0,
    **{k: v[0] for k, v in LEAFY_BENCHMARKS_INR_Q.items()},
}

AGMARKNET_COMMODITY_MAP: Dict[str, str] = {
    "coriander": "Coriander(Leaves)",
    "corianderleaves": "Coriander(Leaves)",
    "palak": "Spinach",
    "spinach": "Spinach",
    "methi": "Methi(Leaves)",
    "fenugreek": "Methi(Leaves)",
    "amaranth": "Amaranthus",
    "amaranthus": "Amaranthus",
    "mint": "Mint(Pudina)",
    "pudina": "Mint(Pudina)",
    "onion": "Onion",
    "tomato": "Tomato",
    "potato": "Potato",
    "garlic": "Garlic",
    "greenchilli": "Green Chilli",
    "pomegranate": "Pomegranate",
    "banana": "Banana",
    "paddy": "Paddy(Dhan)(Basmati)",
}


def _norm_key(val: str | None) -> str:
    base = (val or "").split("(")[0].split("/")[0]
    return "".join(ch for ch in base.strip().lower() if ch.isalnum())


def ensure_price_cache(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS mandi_price_cache (
            crop_key TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'Karnataka',
            market TEXT NOT NULL DEFAULT 'Regional APMC',
            modal_price_inr_q REAL NOT NULL,
            arrival_date TEXT,
            source TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (crop_key, state)
        )
        """
    )
    cols = {r[1] for r in con.execute("PRAGMA table_info(mandi_price_cache)").fetchall()}
    if "arrival_date" not in cols:
        con.execute("ALTER TABLE mandi_price_cache ADD COLUMN arrival_date TEXT")
    con.commit()


def _parse_arrival_age_days(arrival_date: str | None) -> float | None:
    if not arrival_date:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            dt = datetime.strptime(arrival_date.strip(), fmt).replace(tzinfo=timezone.utc)
            return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
        except ValueError:
            continue
    return None


def fetch_live_mandi_price(
    crop_name: str,
    state: str = "Karnataka",
    db: str | Path = DB,
    max_age_hours: int = 6,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    key = _norm_key(crop_name)
    state_clean = (state or "Karnataka").strip() or "Karnataka"
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    try:
        ensure_price_cache(con)
        cached = con.execute(
            "SELECT * FROM mandi_price_cache WHERE crop_key=? AND LOWER(state)=LOWER(?)",
            (key, state_clean),
        ).fetchone()

        if cached and not force_refresh:
            age_hrs = (now_dt - datetime.fromisoformat(cached["fetched_at"])).total_seconds() / 3600.0
            if age_hrs <= max_age_hours:
                age_days = _parse_arrival_age_days(cached["arrival_date"])
                is_stale = bool(age_days is not None and age_days > 2.0)
                row = dict(cached)
                row["is_stale"] = is_stale
                row["bundle_price_inr"] = LEAFY_BENCHMARKS_INR_Q.get(key, (None, None))[1]
                return row

        api_key = os.getenv("DATA_GOV_API_KEY", "").strip()
        commodity = AGMARKNET_COMMODITY_MAP.get(key, crop_name.split("(")[0].strip())

        if api_key:
            params = urllib.parse.urlencode(
                {
                    "api-key": api_key,
                    "format": "json",
                    "limit": "20",
                    "filters[state]": state_clean,
                    "filters[commodity]": commodity,
                }
            )
            url = f"https://api.data.gov.in/resource/{AGMARKNET_RESOURCE_ID}?{params}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "AgroTraceAI/1.0"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                records = payload.get("records") or []
                prices = [
                    float(r["modal_price"])
                    for r in records
                    if r.get("modal_price") and float(r["modal_price"]) > 0
                ]
                if prices:
                    avg_modal = round(sum(prices) / len(prices), 2)
                    market_name = records[0].get("market") or f"{state_clean} APMC"
                    arrival_date = records[0].get("arrival_date") or now_dt.strftime("%Y-%m-%d")
                    age_days = _parse_arrival_age_days(arrival_date)
                    is_stale = bool(age_days is not None and age_days > 2.0)
                    con.execute(
                        """
                        INSERT INTO mandi_price_cache
                            (crop_key, state, market, modal_price_inr_q, arrival_date, source, fetched_at)
                        VALUES (?, ?, ?, ?, ?, 'agmarknet_live', ?)
                        ON CONFLICT(crop_key, state) DO UPDATE SET
                            market=excluded.market,
                            modal_price_inr_q=excluded.modal_price_inr_q,
                            arrival_date=excluded.arrival_date,
                            source=excluded.source,
                            fetched_at=excluded.fetched_at
                        """,
                        (key, state_clean, market_name, avg_modal, arrival_date, now_iso),
                    )
                    con.commit()
                    return {
                        "crop_key": key,
                        "state": state_clean,
                        "market": market_name,
                        "modal_price_inr_q": avg_modal,
                        "arrival_date": arrival_date,
                        "source": "agmarknet_live",
                        "fetched_at": now_iso,
                        "is_stale": is_stale,
                        "bundle_price_inr": LEAFY_BENCHMARKS_INR_Q.get(key, (None, None))[1],
                    }
            except Exception:
                pass

        if cached:
            row = dict(cached)
            row["source"] = (
                f"cached_{row['source']}"
                if not str(row["source"]).startswith("cached_")
                else row["source"]
            )
            row["is_stale"] = True
            row["bundle_price_inr"] = LEAFY_BENCHMARKS_INR_Q.get(key, (None, None))[1]
            return row

        is_leafy = key in LEAFY_BENCHMARKS_INR_Q
        return {
            "crop_key": key,
            "state": state_clean,
            "market": f"{state_clean} Peri-Urban / Local Benchmark",
            "modal_price_inr_q": FALLBACK_PRICES_INR_Q.get(key, 2500.0),
            "arrival_date": None,
            "source": "peri_urban_estimate" if is_leafy else "local_benchmark",
            "fetched_at": now_iso,
            "is_stale": True,
            "bundle_price_inr": LEAFY_BENCHMARKS_INR_Q.get(key, (None, None))[1],
        }
    finally:
        con.close()
