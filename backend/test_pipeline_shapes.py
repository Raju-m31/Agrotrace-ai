from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.pipeline import analyze_plot, approve_crop, simulate_crop
from backend.step1_2_engine import score_crops_step2
from backend.step3_ledger import on_approve


def test_canonical_dedup_and_no_live_quote_isolation() -> None:
    step1_payload = {
        "plot_id": "KA-DVG-01",
        "region": "Davangere",
        "location": {
            "region_code": "IN-KARN-Davangere",
            "district": "Davangere",
            "state": "Karnataka",
        },
        "coordinates": {"lat": 14.4644, "lon": 75.9218},
        "soil": {"ph": 6.6, "moisture_pct": 50.0, "source": "verified_input"},
        "weather": {"avg_temp_c": 27.0},
        "mandi_prices": {
            "Paddy(Common)": {
                "modal_price_inr": 2300.0,
                "market": "Davangere APMC",
                "arrival_date": "2026-12-26",
                "status": "live",
            },
            "Paddy": {
                "modal_price_inr": 2250.0,
                "market": "Davangere APMC",
                "arrival_date": "2026-12-25",
                "status": "live",
            },
            "DragonFruit": {
                "modal_price_inr": None,
                "market": "N/A",
                "arrival_date": None,
                "status": "missing",
            },
        },
    }

    scored = score_crops_step2(step1_payload=step1_payload, area_acres=2.0)
    assert isinstance(scored, list)
    assert len(scored) >= 2

    paddy_rows = [c for c in scored if c.get("canonical_key") == "paddy"]
    assert len(paddy_rows) == 1
    assert paddy_rows[0]["live_price_per_quintal_inr"] == 2300.0

    dragon_rows = [c for c in scored if c.get("canonical_key") == "dragonfruit"]
    if dragon_rows:
        assert dragon_rows[0]["decision_tier"] == "no_live_quote"


def test_on_approve_is_idempotent_on_sqlite(tmp_path: Path) -> None:
    db_path = tmp_path / "ledger_idempotent.db"

    first = on_approve(
        crop_id="Maize",
        plot_id="PLOT-101",
        region="IN-KARN-Davangere",
        area_acres=4.5,
        db=db_path,
        sync_supabase=False,
    )
    assert first["committed_acres"] == 4.5

    second = on_approve(
        crop_id="Maize",
        plot_id="PLOT-101",
        region="IN-KARN-Davangere",
        area_acres=4.5,
        db=db_path,
        sync_supabase=False,
    )
    assert second["committed_acres"] == 4.5

    switched = on_approve(
        crop_id="Paddy(Common)",
        plot_id="PLOT-101",
        region="IN-KARN-Davangere",
        area_acres=3.0,
        db=db_path,
        sync_supabase=False,
    )
    assert switched["canonical_key"] == "paddy"
    assert switched["committed_acres"] == 3.0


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
        lambda payload, db=None, top_n=3, use_live_supabase=True: list(
            payload.get("crops") or payload.get("ranked_crops") or []
        )[:top_n],
    )

    db_path = tmp_path / "ledger_test.db"
    result = analyze_plot(
        {"plot_id": "KA-DVG-01", "area_acres": 4.5, "budget_inr": 45000, "season": "Rabi"},
        db=db_path,
        top_n=3,
        use_live_supabase=False,
    )
    assert result["region_code"] == "IN-KARN-Davangere"
    assert result["step1_discovered_count"] == 1
    assert len(result["ranked_crops"]) == 1

    sim = simulate_crop(
        result,
        crop_name="Maize",
        extra_acres=(0, 100),
        db=db_path,
        use_live_supabase=False,
    )
    assert sim["crop_name"] == "Maize"
    assert len(sim["scenarios"]) == 2

    approved_1 = approve_crop(
        crop_id="Maize",
        plot_id="KA-DVG-01",
        region="IN-KARN-Davangere",
        area_acres=4.5,
        sync_supabase=False,
        db=db_path,
    )
    approved_2 = approve_crop(
        crop_id="Maize",
        plot_id="KA-DVG-01",
        region="IN-KARN-Davangere",
        area_acres=4.5,
        sync_supabase=False,
        db=db_path,
    )
    assert approved_1["committed_acres"] == 4.5
    assert approved_2["committed_acres"] == 4.5


def test_on_approve_resolves_variant_before_supabase_rpc(
    monkeypatch: Any,
    tmp_path: Path,
) -> None:
    class _FakeExec:
        def __init__(self, data: Any) -> None:
            self.data = data

    class _FakeTable:
        def select(self, *_args: Any) -> "_FakeTable":
            return self

        def eq(self, *_args: Any) -> "_FakeTable":
            return self

        def execute(self) -> _FakeExec:
            return _FakeExec([{"crop_name": "Paddy"}, {"crop_name": "Maize"}])

    class _FakeSupabase:
        def table(self, _name: str) -> _FakeTable:
            return _FakeTable()

    rpc_calls: list[tuple[str, str, float]] = []

    def _fake_rpc(
        _sb: Any,
        region_code: str,
        crop_name: str,
        delta_acres: float,
    ) -> list[dict[str, Any]]:
        rpc_calls.append((region_code, crop_name, delta_acres))
        return [
            {
                "region_code": region_code,
                "crop_name": crop_name,
                "planted_acres": 490.0 + delta_acres,
            }
        ]

    monkeypatch.setattr("backend.supabase_store.get_supabase_client", lambda: _FakeSupabase())
    monkeypatch.setattr("backend.supabase_store.commit_planting_acres_rpc", _fake_rpc)

    db_path = tmp_path / "rpc_variant_test.db"
    res = on_approve(
        crop_id="Paddy(Common)",
        plot_id="KA-DVG-99",
        region="IN-KARN-Davangere",
        area_acres=2.5,
        db=db_path,
        sync_supabase=True,
    )

    assert rpc_calls == [("IN-KARN-Davangere", "Paddy", 2.5)]
    assert res["canonical_key"] == "paddy"
    assert res["committed_acres"] == 2.5