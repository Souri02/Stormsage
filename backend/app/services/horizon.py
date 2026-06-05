from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.multioutput import MultiOutputRegressor

from app.services.modeling import (
    _STATE_ABBR,
    _expm1_targets,
    _log1p_targets,
    compute_risk_score,
)

HORIZON_TARGET_COLS = ["prop_t", "crop_t", "inj_t", "fat_t"]


HORIZON_FEATURE_COLS = [
    "month_sin",
    "month_cos",
    "year_norm",
    "event_count_t",
    "prop_t",
    "crop_t",
    "inj_t",
    "fat_t",
    "event_count_rm3",
    "prop_rm3",
    "crop_rm3",
    "inj_rm3",
    "fat_rm3",
]

YEAR_MIN = 2005


@dataclass(frozen=True)
class HorizonTrainResult:
    model_path: Path
    rows: int
    base_year: int


def _year_norm(year: int, span: float) -> float:
    return (year - YEAR_MIN) / max(span, 1.0)


def _add_cyclical_month(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["month_sin"] = np.sin(2 * np.pi * out["month"] / 12.0)
    out["month_cos"] = np.cos(2 * np.pi * out["month"] / 12.0)
    return out


def train_horizon_model(con: duckdb.DuckDBPyConnection, *, artifacts_dir: Path) -> HorizonTrainResult:
    base_year = int(con.execute("SELECT MAX(year) FROM train_matrix;").fetchone()[0])
    span = max(base_year - YEAR_MIN, 1)

    df = con.execute(
        f"""
        SELECT
          geoid,
          "STATE" AS state,
          county,
          year,
          month,
          event_count_t,
          prop_t,
          crop_t,
          inj_t,
          fat_t,
          event_count_rm3,
          prop_rm3,
          crop_rm3,
          inj_rm3,
          fat_rm3
        FROM train_matrix;
        """
    ).df()

    df = _add_cyclical_month(df)
    df["year_norm"] = df["year"].apply(lambda y: _year_norm(int(y), span))

    X = df[HORIZON_FEATURE_COLS].to_numpy(dtype=np.float32)
    y = df[HORIZON_TARGET_COLS].to_numpy(dtype=np.float64)
    y = _log1p_targets(y)

    base = HistGradientBoostingRegressor(
        learning_rate=0.06,
        max_depth=7,
        max_iter=300,
        l2_regularization=0.1,
        random_state=42,
    )
    model = MultiOutputRegressor(base)
    model.fit(X, y)

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "horizon_model.joblib"
    joblib.dump(
        {
            "model": model,
            "feature_cols": HORIZON_FEATURE_COLS,
            "target_cols": HORIZON_TARGET_COLS,
            "transform": "log1p",
            "base_year": base_year,
            "year_span": span,
        },
        out_path,
    )
    return HorizonTrainResult(model_path=out_path, rows=int(len(df)), base_year=base_year)


def _load_horizon_bundle(model_path: Path) -> dict:
    return joblib.load(model_path)


def predict_horizon(
    con: duckdb.DuckDBPyConnection,
    *,
    model_path: Path,
    month: int,
    horizon_years: int = 10,
    base_year: int | None = None,
) -> list[dict]:
    """
    Predict county risk for the same calendar month across the next N years.
    Uses the latest historical month profile per county + horizon model extrapolation in year_norm.
    """
    bundle = _load_horizon_bundle(model_path)
    model = bundle["model"]
    feature_cols = bundle["feature_cols"]
    transform = bundle.get("transform")
    hist_base = int(bundle["base_year"])
    span = float(bundle.get("year_span", max(hist_base - YEAR_MIN, 1)))

    if base_year is None:
        base_year = hist_base
    start_year = base_year + 1
    end_year = base_year + horizon_years

    df = con.execute(
        """
        WITH ranked AS (
          SELECT
            geoid,
            "STATE" AS state,
            county,
            month,
            event_count_t,
            prop_t,
            crop_t,
            inj_t,
            fat_t,
            event_count_rm3,
            prop_rm3,
            crop_rm3,
            inj_rm3,
            fat_rm3,
            ROW_NUMBER() OVER (PARTITION BY geoid ORDER BY year DESC) AS rn
          FROM train_matrix
          WHERE month = ?
        )
        SELECT
          geoid, state, county, month,
          event_count_t, prop_t, crop_t, inj_t, fat_t,
          event_count_rm3, prop_rm3, crop_rm3, inj_rm3, fat_rm3
        FROM ranked
        WHERE rn = 1;
        """,
        [month],
    ).df()

    if df.empty:
        return []

    df = _add_cyclical_month(df)
    snapshots: list[dict] = []

    for target_year in range(start_year, end_year + 1):
        frame = df.copy()
        frame["year_norm"] = _year_norm(target_year, span)
        X = frame[feature_cols].to_numpy(dtype=np.float32)
        yhat = model.predict(X)
        if transform == "log1p":
            yhat = _expm1_targets(yhat)

        items: list[dict] = []
        for i in range(len(frame)):
            prop, crop, inj, fat = [float(v) if np.isfinite(v) else 0.0 for v in yhat[i]]
            state_name = str(frame.iloc[i]["state"])
            state = _STATE_ABBR.get(state_name.upper(), state_name)
            items.append(
                {
                    "geoid": str(frame.iloc[i]["geoid"]),
                    "state": state,
                    "county": str(frame.iloc[i]["county"]),
                    "risk_score": compute_risk_score(prop, crop, inj, fat),
                    "expected_property_damage_usd": max(0.0, prop),
                    "expected_crop_damage_usd": max(0.0, crop),
                    "expected_injuries": max(0.0, inj),
                    "expected_fatalities": max(0.0, fat),
                }
            )
        snapshots.append({"year": target_year, "month": month, "items": items})

    return snapshots


def predict_horizon_seasonal_fallback(
    con: duckdb.DuckDBPyConnection,
    *,
    month: int,
    horizon_years: int = 10,
    base_year: int | None = None,
) -> list[dict]:
    """Seasonal mean + linear trend per county-month (no ML artifact required)."""
    if base_year is None:
        base_year = int(con.execute("SELECT MAX(year) FROM county_monthly;").fetchone()[0])

    profile = con.execute(
        """
        SELECT
          geoid,
          state,
          county,
          AVG(property_damage_usd) AS avg_prop,
          AVG(crop_damage_usd) AS avg_crop,
          AVG(injuries) AS avg_inj,
          AVG(fatalities) AS avg_fat,
          REGR_SLOPE(property_damage_usd, year) AS slope_prop,
          REGR_SLOPE(crop_damage_usd, year) AS slope_crop,
          REGR_SLOPE(injuries, year) AS slope_inj,
          REGR_SLOPE(fatalities, year) AS slope_fat
        FROM county_monthly
        WHERE month = ?
        GROUP BY geoid, state, county;
        """,
        [month],
    ).df()

    snapshots: list[dict] = []
    for target_year in range(base_year + 1, base_year + horizon_years + 1):
        years_ahead = target_year - base_year
        items: list[dict] = []
        for _, row in profile.iterrows():
            prop = max(0.0, float(row.avg_prop or 0) + float(row.slope_prop or 0) * years_ahead)
            crop = max(0.0, float(row.avg_crop or 0) + float(row.slope_crop or 0) * years_ahead)
            inj = max(0.0, float(row.avg_inj or 0) + float(row.slope_inj or 0) * years_ahead)
            fat = max(0.0, float(row.avg_fat or 0) + float(row.slope_fat or 0) * years_ahead)
            state_name = str(row.state)
            state = _STATE_ABBR.get(state_name.upper(), state_name)
            items.append(
                {
                    "geoid": str(row.geoid),
                    "state": state,
                    "county": str(row.county),
                    "risk_score": compute_risk_score(prop, crop, inj, fat),
                    "expected_property_damage_usd": prop,
                    "expected_crop_damage_usd": crop,
                    "expected_injuries": inj,
                    "expected_fatalities": fat,
                }
            )
        snapshots.append({"year": target_year, "month": month, "items": items})
    return snapshots
