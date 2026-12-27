from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.api import app


def test_api_health_analyze_simulate_approve(monkeypatch: Any, tmp_path: Path) -> None:
    db_path = str(tmp_path / "api_test.db")

    fake_analysis = {
        "plot_id": "KA-DVG-01",
        "region": "Davangere",
        "region_code": "IN-KARN-Davangere",
        "step1_discovered_count": 1,
        "counts": {"actionable": 1, "needs_calibration": 0, "no_live_quote": 0},
        "ranked_crops": [{"crop_name": "Maize", "decision_tier": "actionable"}],
        "step2_payload": {"region_code": "IN-KARN-Davangere", "crops": []},
    }

    monkeypatch.setattr("backend.api.analyze_plot", lambda *_args, **_kwargs: fake_analysis)
    monkeypatch.setattr(
        "backend.api.simulate_crop",
        lambda _payload, crop_name, extra_acres=(0, 100), **_kwargs: {
            "crop_name": crop_name,
            "scenarios": [{"extra_acres": a} for a in extra_acres],
        },
    )

    client = TestClient(app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_analyze = client.post(
        "/analyze",
        json={
            "plot_id": "KA-DVG-01",
            "place_name": "Davangere",
            "area_acres": 4.5,
            "budget_inr": 45000,
            "season": "Rabi",
            "top_n": 5,
            "use_live_supabase": False,
            "db_path": db_path,
        },
    )
    assert r_analyze.status_code == 200
    assert r_analyze.json()["region_code"] == "IN-KARN-Davangere"

    r_sim = client.post(
        "/simulate",
        json={
            "crop_name": "Maize",
            "analysis_or_step2": fake_analysis,
            "extra_acres": [0, 100],
            "use_live_supabase": False,
            "db_path": db_path,
        },
    )
    assert r_sim.status_code == 200
    assert len(r_sim.json()["scenarios"]) == 2

    r_approve = client.post(
        "/approve",
        json={
            "crop_id": "Maize",
            "plot_id": "KA-DVG-01",
            "region": "IN-KARN-Davangere",
            "area_acres": 4.5,
            "sync_supabase": False,
            "db_path": db_path,
        },
    )
    assert r_approve.status_code == 200
    assert r_approve.json()["committed_acres"] == 4.5