from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

UNKNOWN_CAT = "__unknown__"


def clean_apy_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    cleaned = df.copy()
    cleaned.columns = [c.strip().lower().replace(" ", "_") for c in cleaned.columns]

    for col in ("state_name", "district_name", "crop_name", "season", "crop_year"):
        cleaned[col] = cleaned[col].astype(str).str.strip()

    cleaned["crop_type"] = (
        cleaned["crop_type"]
        .fillna("unknown")
        .astype(str)
        .str.strip()
        .replace({"": "unknown", "nan": "unknown"})
    )

    total_mask = (
        cleaned["district_name"].str.lower().str.contains("total|others|state", regex=True)
        | cleaned["state_name"].str.lower().isin({"", "nan", "none"})
        | cleaned["crop_name"].str.lower().isin({"", "nan", "none"})
    )
    cleaned = cleaned[~total_mask].copy()

    cleaned["year_num"] = pd.to_numeric(
        cleaned["crop_year"].str.slice(0, 4), errors="coerce"
    ).fillna(pd.to_numeric(cleaned["year"], errors="coerce"))
    cleaned["area"] = pd.to_numeric(cleaned["area"], errors="coerce")
    cleaned["production"] = pd.to_numeric(cleaned["production"], errors="coerce")
    cleaned["yield"] = pd.to_numeric(cleaned["yield"], errors="coerce")

    if "missing_production" in cleaned.columns:
        missing_prod = (
            cleaned["missing_production"].astype(str).str.lower().isin({"true", "1", "yes"})
        )
        cleaned = cleaned[~missing_prod].copy()

    cleaned = cleaned.dropna(subset=["year_num", "area", "yield"])
    cleaned = cleaned[
        (cleaned["year_num"] >= 1997)
        & (cleaned["area"] > 0)
        & np.isfinite(cleaned["area"])
        & (cleaned["yield"] >= 0)
        & np.isfinite(cleaned["yield"])
    ].copy()

    upper_cap = float(cleaned["yield"].quantile(0.999))
    cleaned["yield_clipped"] = cleaned["yield"].clip(lower=0.0, upper=upper_cap)
    cleaned["target"] = np.log1p(cleaned["yield_clipped"])

    if "as_of_release" in cleaned.columns:
        cleaned = cleaned.sort_values("as_of_release")
    cleaned = cleaned.drop_duplicates(
        subset=["state_name", "district_name", "crop_name", "season", "year_num"],
        keep="last",
    )

    return cleaned.sort_values(
        ["state_name", "district_name", "crop_name", "season", "year_num"]
    ).reset_index(drop=True)


def add_lag_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    grp = out.groupby(["state_name", "district_name", "crop_name", "season"], observed=False)

    out["prev_yield"] = grp["yield_clipped"].shift(1)
    out["roll3_yield"] = grp["yield_clipped"].transform(
        lambda s: s.shift(1).rolling(3, min_periods=1).mean()
    )
    out["prev_area"] = grp["area"].shift(1)
    out["crop_season_avg_yield"] = out.groupby(
        ["crop_name", "season"], observed=False
    )["yield_clipped"].transform("mean")

    return out.dropna(subset=["prev_yield", "roll3_yield", "prev_area"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("data/ds_des_india_district_crop_apy_1997_2023.csv"),
    )
    parser.add_argument("--out-dir", type=Path, default=Path("models/real_yield_v1"))
    parser.add_argument("--cutoff-year", type=int, default=2022)
    args = parser.parse_args()

    raw_df = pd.read_csv(args.data, low_memory=False)
    cleaned_df = clean_apy_dataframe(raw_df)
    feat_df = add_lag_features(cleaned_df)

    cat_cols = ["state_name", "district_name", "crop_name", "crop_type", "season"]
    num_cols = ["prev_yield", "roll3_yield", "prev_area", "crop_season_avg_yield"]
    feature_cols = cat_cols + num_cols

    train_mask = feat_df["year_num"] <= args.cutoff_year
    test_mask = feat_df["year_num"] > args.cutoff_year

    categories: dict[str, list[str]] = {}
    for col in cat_cols:
        train_vals = (
            feat_df.loc[train_mask, col]
            .fillna(UNKNOWN_CAT)
            .astype(str)
            .str.strip()
            .replace({"": UNKNOWN_CAT, "nan": UNKNOWN_CAT, "None": UNKNOWN_CAT})
        )
        vocab = sorted(set(train_vals.tolist()) | {UNKNOWN_CAT})
        categories[col] = vocab
        dtype = pd.CategoricalDtype(categories=vocab, ordered=False)
        feat_df[col] = pd.Categorical(
            feat_df[col]
            .fillna(UNKNOWN_CAT)
            .astype(str)
            .str.strip()
            .replace({"": UNKNOWN_CAT, "nan": UNKNOWN_CAT, "None": UNKNOWN_CAT}),
            dtype=dtype,
        )

    train_df = feat_df[train_mask]
    test_df = feat_df[test_mask]

    model = xgb.XGBRegressor(
        n_estimators=500,
        learning_rate=0.05,
        max_depth=7,
        subsample=0.85,
        colsample_bytree=0.85,
        tree_method="hist",
        enable_categorical=True,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(
        train_df[feature_cols],
        train_df["target"],
        eval_set=[(test_df[feature_cols], test_df["target"])],
        verbose=False,
    )

    pred_log = model.predict(test_df[feature_cols])
    pred_yield = np.expm1(np.clip(pred_log, 0.0, None))
    true_yield = test_df["yield_clipped"].to_numpy()

    metrics = {
        "raw_rows": int(len(raw_df)),
        "cleaned_rows": int(len(cleaned_df)),
        "feature_rows": int(len(feat_df)),
        "train_rows": int(len(train_df)),
        "test_rows": int(len(test_df)),
        "cutoff_year": int(args.cutoff_year),
        "rmse_t_ha": float(root_mean_squared_error(true_yield, pred_yield)),
        "mae_t_ha": float(mean_absolute_error(true_yield, pred_yield)),
        "r2_log_target": float(r2_score(test_df["target"], pred_log)),
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    model.save_model(args.out_dir / "model.json")

    meta = {
        "feature_cols": feature_cols,
        "cat_cols": cat_cols,
        "num_cols": num_cols,
        "categories": categories,
        "unknown_token": UNKNOWN_CAT,
        "target_transform": "log1p",
        "cutoff_year": int(args.cutoff_year),
    }
    (args.out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    latest_lags = (
        cleaned_df.sort_values("year_num")
        .groupby(["state_name", "district_name", "crop_name", "season"], as_index=False)
        .tail(1)[
            [
                "state_name",
                "district_name",
                "crop_name",
                "crop_type",
                "season",
                "year_num",
                "area",
                "yield_clipped",
            ]
        ]
        .rename(
            columns={
                "year_num": "last_year",
                "area": "prev_area",
                "yield_clipped": "prev_yield",
            }
        )
    )
    latest_lags.to_parquet(args.out_dir / "latest_lags.parquet", index=False)
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()