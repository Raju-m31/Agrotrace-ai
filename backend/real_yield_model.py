from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import xgboost as xgb

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "real_yield_v1"
_MODEL: xgb.XGBRegressor | None = None
_LAGS: pd.DataFrame | None = None


def predict_yield_t_ha(
    state_name: str,
    district_name: str,
    crop_name: str,
    season: str,
    fallback_yield_t_ha: float = 1.5,
) -> float:
    global _MODEL, _LAGS
    model_path = MODEL_DIR / "model.json"
    lags_path = MODEL_DIR / "latest_lags.parquet"
    if not model_path.exists() or not lags_path.exists():
        return float(fallback_yield_t_ha)

    if _MODEL is None:
        m = xgb.XGBRegressor()
        m.load_model(model_path)
        _MODEL = m
    if _LAGS is None:
        _LAGS = pd.read_parquet(lags_path)

    state_q = state_name.strip().lower()
    dist_q = district_name.strip().lower()
    crop_q = crop_name.strip().lower()
    season_q = (season or "").strip().lower()

    sub = _LAGS[
        (_LAGS["state_name"].astype(str).str.strip().str.lower() == state_q)
        & (_LAGS["district_name"].astype(str).str.strip().str.lower() == dist_q)
        & (_LAGS["crop_name"].astype(str).str.strip().str.lower() == crop_q)
    ]
    if season_q and "season" in sub.columns:
        season_sub = sub[sub["season"].astype(str).str.strip().str.lower() == season_q]
        if not season_sub.empty:
            sub = season_sub
    if sub.empty:
        sub = _LAGS[_LAGS["crop_name"].astype(str).str.strip().str.lower() == crop_q]
    if sub.empty:
        return float(fallback_yield_t_ha)

    row = sub.iloc[0]
    crop_rows = _LAGS[_LAGS["crop_name"].astype(str).str.strip().str.lower() == crop_q]
    crop_season_avg = float(crop_rows["prev_yield"].mean()) if not crop_rows.empty else float(fallback_yield_t_ha)

    X = pd.DataFrame([{
        "state_name": str(row["state_name"]),
        "district_name": str(row["district_name"]),
        "crop_name": str(row["crop_name"]),
        "crop_type": str(row.get("crop_type") or "unknown"),
        "season": season or str(row["season"]),
        "prev_yield": float(row["prev_yield"]),
        "roll3_yield": float(row["prev_yield"]),
        "prev_area": float(row["prev_area"]),
        "crop_season_avg_yield": crop_season_avg,
    }])
    for col in ("state_name", "district_name", "crop_name", "crop_type", "season"):
        X[col] = X[col].astype("category")

    pred_log = float(_MODEL.predict(X)[0])
    return max(0.0, float(np.expm1(max(0.0, pred_log))))
