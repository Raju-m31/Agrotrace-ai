"""Test saturation & price-impact what-if scenarios for a selected crop."""
import json

from backend.step1_2_engine import run_step1_2
from backend.step3_ledger import DATA, simulate


def main() -> None:
    sample_file = DATA / "sample_step2_output.json"
    if sample_file.exists():
        sample = json.loads(sample_file.read_text(encoding="utf-8"))
        print("Simulation on sample_step2_output.json:")
        print(json.dumps(simulate(sample, "ragi"), indent=2))

    live_s12 = run_step1_2({
        "plot_id": "KA-HAS-01",
        "area_acres": 4.5,
        "water_availability": "medium",
        "budget_inr": 45000,
        "season": "Rabi",
    })
    top_crop = live_s12["candidate_crops"][0]["crop_name"]
    print(f"\nSimulation on live Step 1-2 top crop ({top_crop}):")
    print(json.dumps(simulate(live_s12, top_crop), indent=2))


if __name__ == "__main__":
    main()