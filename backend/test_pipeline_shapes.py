from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.pipeline import analyze_plot, approve_crop, simulate_crop
from backend.step1_2_engine import score_crops_step2


def test_dedups_paddy_variants_and_prefers_live_price() -> None:
    step1 = {
        "location": {"region_code": "IN-KARN-Davangere", "district": "Davangere"},
        "weather": {"temp_c": 27.0, "soil_moisture_pct": 50.0},
        "soil": {"soil_ph": 6.6, "soil_moisture_pct": 50.0, "status": "verified_input"},
        "mandi_prices": {
            "Paddy(Common)": {
                "modal_price_inr": 2400.0,
                "market": "Davangere APMC",
                "arrival_date": "2026-12-26",
                "status": "live",
            },
            "Paddy": {
                "modal_price_inr": None,
                "market": None,
                "arrival_date": None,
                "status": "no_records",
            },
        },
    }
    catalog = [
        {
            "crop_name": "Paddy(Dhan)",
            "yield_q_per_acre": 22.0,
            "break_even_per_quintal_inr": 1700.0,
        }
    ]
    ledger = {"Paddy": {"saturation_pct": 40.0, "channel_availability_score": 85.0}}

    ranked = score_crops_step2(
        step1,
        area_acres=5.0,
        ledger_snapshots=ledger,
        catalog_rows=catalog,
    )
    paddy_rows = [r for r in ranked if r["canonical_key"] == "paddy"]
    assert len(paddy_rows) == 1
    assert paddy_rows[0]["live_price_per_quintal_inr"] == 2400.0
    assert paddy_rows[0]["is_local_district"] is True


def test_unpriced_rows_never_get_overall_score() -> None:
    step1 = {
        "location": {"region_code": "IN-KARN-Davangere", "district": "Davangere"},
        "weather": {"temp_c": 27.0},
        "soil": {"status": "missing_sensor_input"},
        "mandi_prices": {
            "GhostCrop": {"modal_price_inr": None, "status": "no_records"},
            "LiveCrop": {
                "modal_price_inr": 3000.0,
                "market": "Hubballi APMC",
                "arrival_date": "2026-12-26",
                "status": "live",
            },
        },
    }
    ranked = score_crops_step2(step1, area_acres=3.0)
    ghost = next(r for r in ranked if r["crop_name"] == "GhostCrop")
    live = next(r for r in ranked if r["crop_name"] == "LiveCrop")
    assert ghost["overall_score_pct"] is None
    assert ghost["decision_tier"] == "no_live_quote"
    assert live["price_locality"] == "regional_or_mirror"
    assert live["price_age_days"] is not None


def test_analyze_simulate_and_idempotent_approve(
    monkeypatch: Any,
    tmp_path: Path,
) -> None:
    maize_row = {
        "crop_id": "Maize",
        "crop_name": "Maize",
        "canonical_key": "maize",
        "category": "Cereal",
        "fit_score": 0.85,
        "decision_tier": "actionable",
        "raw_weighted_pct": 85.0,
        "overall_score_pct": 85.0,
        "live_price_per_quintal_inr": 2997.0,
        "break_even_per_quintal_inr": 1700.0,
        "expected_quintals": 117.0,
        "yield_range_quintals": {"low": 91.0, "expected": 117.0, "high": 138.0},
        "estimated_cost_inr": 27000,
        "is_local_district": True,
    }
    fake_step1_2 = {
        "plot_id": "KA-DVG-01",
        "region": "Davangere",
        "region_code": "IN-KARN-Davangere",
        "constraints": {"area_acres": 4.5, "budget_inr": 45000, "season": "Rabi"},
        "coordinates": {"lat": 14.4644, "lon": 75.9218},
        "soil_profile": {"ph": 6.6, "moisture_pct": 50.0, "source": "verified_input"},
        "weather_climate": {"avg_temp_c": 27.0},
        "mandi_prices": {
            "Maize": {
                "modal_price_inr": 2997.0,
                "market": "Davangere APMC",
                "arrival_date": "2026-12-26",
                "status": "live",
            }
        },
        "crops": [maize_row],
        "ranked_crops": [maize_row],
    }

    monkeypatch.setattr("backend.pipeline.run_step1_2", lambda _plot_input: fake_step1_2)
    monkeypatch.setattr(
        "backend.pipeline.rank_crops",
        lambda payload, db=None, top_n=3: list(payload.get("crops") or payload.get("ranked_crops") or [])[:top_n],
    )

    db_path = tmp_path / "ledger_test.db"
    result = analyze_plot(
        {"plot_id": "KA-DVG-01", "area_acres": 4.5, "budget_inr": 45000, "season": "Rabi"},
        db=db_path,
        top_n=3,
    )
    assert result["region_code"] == "IN-KARN-Davangere"
    assert result["step1_discovered_count"] == 1
    assert result["ranked_crops"][0]["crop_name"] == "Maize"

    sim = simulate_crop(result, "Maize", extra_acres=(0, 100), db=db_path)
    assert len(sim["scenarios"]) == 2

    first_approve = approve_crop("Maize", "KA-DVG-01", "Davangere", 4.5, db=db_path)
    second_approve = approve_crop("Maize", "KA-DVG-01", "Davangere", 4.5, db=db_path)
    assert first_approve["committed_acres"] == 4.5
    assert second_approve["committed_acres"] == first_approve["committed_acres"]
    assert second_approve["saturation_pct"] == first_approve["saturation_pct"]