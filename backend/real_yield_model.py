from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "models" / "real_yield_v1"
MODEL_JSON_PATH = MODEL_DIR / "model.json"
META_JSON_PATH = MODEL_DIR / "meta.json"
LAGS_PARQUET_PATH = MODEL_DIR / "latest_lags.parquet"

DEFAULT_CAT_COLS = ["state_name", "district_name", "crop_name", "crop_type", "season"]
DEFAULT_NUM_COLS = ["prev_yield", "roll3_yield", "prev_area", "crop_season_avg_yield"]
UNKNOWN_TOKEN = "__unknown__"

DISTRICT_ALIASES = {
    "davangere": "Davanagere",
    "bengaluru": "Bangalore",
    "bengaluru urban": "Bangalore Urban",
    "bengaluru rural": "Bangalore Rural",
    "mysuru": "Mysore",
}

_MODEL_CACHE: Dict[str, Any] = {
    "loaded": False,
    "path": None,
    "estimator": None,
    "meta": {},
}
_LAGS_CACHE: Optional[pd.DataFrame] = None


def _load_lags() -> Optional[pd.DataFrame]:
    global _LAGS_CACHE
    if _LAGS_CACHE is not None:
        return _LAGS_CACHE
    if not LAGS_PARQUET_PATH.exists():
        return None
    try:
        df = pd.read_parquet(LAGS_PARQUET_PATH)
        for col in ("state_name", "district_name", "crop_name", "season"):
            if col in df.columns:
                df[f"_{col}_norm"] = df[col].astype(str).str.strip().str.lower()
        _LAGS_CACHE = df
        return df
    except Exception:
        return None


def _load_meta(meta_path: Path = META_JSON_PATH) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                meta.update(data)
        except Exception:
            pass

    cats = dict(meta.get("categories") or {})
    lags_df = _load_lags()
    if lags_df is not None:
        for col in DEFAULT_CAT_COLS:
            if not cats.get(col) and col in lags_df.columns:
                vals = (
                    lags_df[col]
                    .dropna()
                    .astype(str)
                    .str.strip()
                    .loc[lambda s: (s != "") & (s.str.lower() != "nan")]
                    .unique()
                    .tolist()
                )
                cats[col] = sorted(set(vals) | {UNKNOWN_TOKEN})
            elif cats.get(col) and UNKNOWN_TOKEN not in cats[col]:
                cats[col] = list(cats[col]) + [UNKNOWN_TOKEN]

    meta.setdefault("cat_cols", DEFAULT_CAT_COLS)
    meta.setdefault("num_cols", DEFAULT_NUM_COLS)
    meta.setdefault("feature_cols", list(meta["cat_cols"]) + list(meta["num_cols"]))
    meta.setdefault("target_transform", "log1p")
    meta["categories"] = cats
    return meta


def _load_model(model_path: Path = MODEL_JSON_PATH) -> Tuple[Any, Dict[str, Any]]:
    resolved = str(model_path.resolve())
    if _MODEL_CACHE["loaded"] and _MODEL_CACHE.get("path") == resolved:
        return _MODEL_CACHE["estimator"], _MODEL_CACHE["meta"]

    meta = _load_meta(model_path.parent / "meta.json")
    estimator = None

    if model_path.exists():
        try:
            import xgboost as xgb

            reg = xgb.XGBRegressor(n_jobs=1, enable_categorical=True)
            reg.load_model(str(model_path))
            estimator = reg
        except Exception:
            try:
                import xgboost as xgb

                booster = xgb.Booster()
                booster.load_model(str(model_path))
                booster.set_param({"nthread": 1})
                estimator = booster
            except Exception:
                estimator = None

    _MODEL_CACHE.update(
        {
            "loaded": True,
            "path": resolved,
            "estimator": estimator,
            "meta": meta,
        }
    )
    return estimator, meta


def _resolve_feature_names(estimator: Any, meta: Dict[str, Any]) -> List[str]:
    est_names = getattr(estimator, "feature_names_in_", None)
    if est_names is not None and len(est_names) > 0:
        return [str(c) for c in est_names]
    if hasattr(estimator, "get_booster"):
        try:
            b_names = estimator.get_booster().feature_names
            if b_names:
                return [str(c) for c in b_names]
        except Exception:
            pass
    return list(meta.get("feature_cols") or (DEFAULT_CAT_COLS + DEFAULT_NUM_COLS))


def _lookup_lags_for_row(row: Dict[str, Any]) -> Dict[str, float]:
    lags_df = _load_lags()
    fallback = float(row.get("fallback_yield_t_ha") or 2.0)
    defaults = {
        "prev_yield": fallback,
        "roll3_yield": fallback,
        "prev_area": float(row.get("prev_area") or 100.0),
        "crop_season_avg_yield": fallback,
    }
    if lags_df is None or lags_df.empty:
        return defaults

    state_n = str(row.get("state_name") or "").strip().lower()
    dist_n = str(row.get("district_name") or "").strip().lower()
    dist_n = DISTRICT_ALIASES.get(dist_n, dist_n).lower()
    crop_n = str(row.get("crop_name") or "").strip().lower()
    season_n = str(row.get("season") or "").strip().lower()

    sub = lags_df
    if crop_n and "_crop_name_norm" in sub.columns:
        m = sub[sub["_crop_name_norm"] == crop_n]
        if not m.empty:
            sub = m
    if state_n and "_state_name_norm" in sub.columns:
        m = sub[sub["_state_name_norm"] == state_n]
        if not m.empty:
            sub = m
    if dist_n and "_district_name_norm" in sub.columns:
        m = sub[sub["_district_name_norm"] == dist_n]
        if not m.empty:
            sub = m
    if season_n and "_season_norm" in sub.columns:
        m = sub[sub["_season_norm"] == season_n]
        if not m.empty:
            sub = m

    prev_y = float(sub["prev_yield"].median()) if "prev_yield" in sub.columns and not sub.empty else fallback
    prev_a = float(sub["prev_area"].median()) if "prev_area" in sub.columns and not sub.empty else defaults["prev_area"]

    crop_avg = fallback
    if crop_n and "_crop_name_norm" in lags_df.columns:
        cm = lags_df[lags_df["_crop_name_norm"] == crop_n]
        if not cm.empty and "prev_yield" in cm.columns:
            crop_avg = float(cm["prev_yield"].median())

    return {
        "prev_yield": prev_y if np.isfinite(prev_y) and prev_y > 0 else fallback,
        "roll3_yield": prev_y if np.isfinite(prev_y) and prev_y > 0 else fallback,
        "prev_area": prev_a if np.isfinite(prev_a) and prev_a > 0 else defaults["prev_area"],
        "crop_season_avg_yield": crop_avg if np.isfinite(crop_avg) and crop_avg > 0 else fallback,
    }


def _normalize_cat_value(val: Any, col: str, known_list: List[str]) -> str:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        s = ""
    else:
        s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "null", "unknown"}:
        return UNKNOWN_TOKEN if UNKNOWN_TOKEN in known_list else (known_list[0] if known_list else UNKNOWN_TOKEN)

    if col == "district_name":
        s = DISTRICT_ALIASES.get(s.lower(), s)

    if not known_list:
        return s

    if s in known_list:
        return s

    low_map = {k.lower(): k for k in known_list}
    if s.lower() in low_map:
        return low_map[s.lower()]

    return UNKNOWN_TOKEN if UNKNOWN_TOKEN in known_list else known_list[0]


def _build_predict_df(
    rows: List[Dict[str, Any]],
    feature_names: List[str],
    meta: Dict[str, Any],
) -> pd.DataFrame:
    cats_meta: Dict[str, List[str]] = meta.get("categories") or {}
    cat_cols = set(meta.get("cat_cols") or DEFAULT_CAT_COLS)

    records: List[Dict[str, Any]] = []
    for r in rows:
        lags = _lookup_lags_for_row(r)
        rec: Dict[str, Any] = {}
        for col in feature_names:
            if col in cat_cols:
                known = list(cats_meta.get(col) or [])
                val = r.get(col)
                if val is None and col == "crop_type":
                    val = "unknown"
                rec[col] = _normalize_cat_value(val, col, known)
            else:
                raw = r.get(col)
                if raw is None or (isinstance(raw, float) and np.isnan(raw)):
                    raw = lags.get(col, r.get("fallback_yield_t_ha", 2.0))
                try:
                    num = float(raw)
                except Exception:
                    num = float(lags.get(col, 2.0))
                rec[col] = num if np.isfinite(num) else 0.0
        records.append(rec)

    df = pd.DataFrame(records, columns=feature_names)
    for col in feature_names:
        if col in cat_cols:
            known = list(cats_meta.get(col) or [])
            if not known:
                known = sorted(set(df[col].astype(str).tolist()) | {UNKNOWN_TOKEN})
            elif UNKNOWN_TOKEN not in known and df[col].isin([UNKNOWN_TOKEN]).any():
                known = list(known) + [UNKNOWN_TOKEN]
            dtype = pd.CategoricalDtype(categories=known, ordered=False)
            df[col] = pd.Categorical(df[col].astype(str), dtype=dtype)
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype("float64")
    return df


def predict_yield_t_ha_batch(
    rows: List[Dict[str, Any]],
    model_path: Path = MODEL_JSON_PATH,
) -> List[Dict[str, Any]]:
    if not rows:
        return []

    estimator, meta = _load_model(model_path)
    fallbacks = [max(float(r.get("fallback_yield_t_ha") or 2.0), 0.1) for r in rows]

    if estimator is None:
        return [
            {
                "yield_t_ha": round(fb, 3),
                "source": "baseline_fallback",
                "crop_name": r.get("crop_name", "Crop"),
            }
            for r, fb in zip(rows, fallbacks)
        ]

    feature_names = _resolve_feature_names(estimator, meta)
    pred_df = _build_predict_df(rows, feature_names, meta)

    try:
        raw_preds = estimator.predict(pred_df)
    except Exception:
        return [
            {
                "yield_t_ha": round(fb, 3),
                "source": "baseline_fallback",
                "crop_name": r.get("crop_name", "Crop"),
            }
            for r, fb in zip(rows, fallbacks)
        ]

    use_expm1 = meta.get("target_transform") == "log1p"
    results: List[Dict[str, Any]] = []
    for r, fb, raw_val in zip(rows, fallbacks, raw_preds):
        val = float(raw_val)
        if not np.isfinite(val):
            results.append(
                {
                    "yield_t_ha": round(fb, 3),
                    "source": "baseline_fallback",
                    "crop_name": r.get("crop_name", "Crop"),
                }
            )
            continue
        if use_expm1:
            val = float(np.expm1(np.clip(val, 0.0, 12.0)))
        if not np.isfinite(val) or val < 0:
            val = fb
            src = "baseline_fallback"
        else:
            src = "xgboost_real_yield_v1"
        results.append(
            {
                "yield_t_ha": round(val, 3),
                "source": src,
                "crop_name": r.get("crop_name", "Crop"),
            }
        )
    return results


def _build_row(
    crop_name: str = "Crop",
    state: str = "Karnataka",
    district: str = "",
    region: str = "",
    season: str = "Kharif",
    crop_type: str = "unknown",
    fallback_yield_t_ha: float = 2.0,
    prev_area: float | None = None,
    prev_yield: float | None = None,
    roll3_yield: float | None = None,
    crop_season_avg_yield: float | None = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    nested = kwargs.get("kwargs") if isinstance(kwargs.get("kwargs"), dict) else {}
    resolved_state = kwargs.get("state_name") or nested.get("state_name") or state
    resolved_district = (
        district
        or region
        or kwargs.get("district_name")
        or nested.get("district_name")
        or nested.get("district")
        or ""
    )
    row: Dict[str, Any] = {
        "crop_name": crop_name,
        "state_name": resolved_state,
        "district_name": resolved_district,
        "season": nested.get("season") or kwargs.get("season") or season,
        "crop_type": nested.get("crop_type") or kwargs.get("crop_type") or crop_type,
        "fallback_yield_t_ha": fallback_yield_t_ha,
    }
    for k, v in (
        ("prev_area", prev_area),
        ("prev_yield", prev_yield),
        ("roll3_yield", roll3_yield),
        ("crop_season_avg_yield", crop_season_avg_yield),
    ):
        val = v if v is not None else kwargs.get(k, nested.get(k))
        if val is not None:
            row[k] = val
    return row

def predict_yield_t_ha(
    crop_name: str = "Crop",
    state: str = "Karnataka",
    district: str = "",
    season: str = "Kharif",
    crop_type: str = "unknown",
    fallback_yield_t_ha: float = 2.0,
    model_path: Path = MODEL_JSON_PATH,
) -> Dict[str, Any]:
    row = {
        "crop_name": crop_name,
        "state_name": state,
        "district_name": district,
        "season": season,
        "crop_type": crop_type,
        "fallback_yield_t_ha": fallback_yield_t_ha,
    }
    return predict_yield_t_ha_batch([row], model_path=model_path)[0]