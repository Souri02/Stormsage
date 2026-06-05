from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.multioutput import MultiOutputRegressor


FEATURE_COLS = [
    "event_count_t",
    "prop_t",
    "crop_t",
    "inj_t",
    "fat_t",
    "event_count_l1",
    "prop_l1",
    "crop_l1",
    "inj_l1",
    "fat_l1",
    "event_count_rm3",
    "prop_rm3",
    "crop_rm3",
    "inj_rm3",
    "fat_rm3",
]

TARGET_COLS = ["prop_next", "crop_next", "inj_next", "fat_next"]

_STATE_ABBR = {
    "ALABAMA": "AL",
    "ALASKA": "AK",
    "ARIZONA": "AZ",
    "ARKANSAS": "AR",
    "CALIFORNIA": "CA",
    "COLORADO": "CO",
    "CONNECTICUT": "CT",
    "DELAWARE": "DE",
    "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL",
    "GEORGIA": "GA",
    "HAWAII": "HI",
    "IDAHO": "ID",
    "ILLINOIS": "IL",
    "INDIANA": "IN",
    "IOWA": "IA",
    "KANSAS": "KS",
    "KENTUCKY": "KY",
    "LOUISIANA": "LA",
    "MAINE": "ME",
    "MARYLAND": "MD",
    "MASSACHUSETTS": "MA",
    "MICHIGAN": "MI",
    "MINNESOTA": "MN",
    "MISSISSIPPI": "MS",
    "MISSOURI": "MO",
    "MONTANA": "MT",
    "NEBRASKA": "NE",
    "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH",
    "NEW JERSEY": "NJ",
    "NEW MEXICO": "NM",
    "NEW YORK": "NY",
    "NORTH CAROLINA": "NC",
    "NORTH DAKOTA": "ND",
    "OHIO": "OH",
    "OKLAHOMA": "OK",
    "OREGON": "OR",
    "PENNSYLVANIA": "PA",
    "RHODE ISLAND": "RI",
    "SOUTH CAROLINA": "SC",
    "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN",
    "TEXAS": "TX",
    "UTAH": "UT",
    "VERMONT": "VT",
    "VIRGINIA": "VA",
    "WASHINGTON": "WA",
    "WEST VIRGINIA": "WV",
    "WISCONSIN": "WI",
    "WYOMING": "WY",
}


@dataclass(frozen=True)
class TrainResult:
    model_path: Path
    rows: int


def _log1p_targets(y: np.ndarray) -> np.ndarray:
    return np.log1p(np.clip(y, 0, None))


def _expm1_targets(yhat: np.ndarray) -> np.ndarray:
    return np.expm1(yhat)


def compute_risk_score(prop: float, crop: float, inj: float, fat: float) -> float:
    prop = 0.0 if not np.isfinite(prop) else max(0.0, float(prop))
    inj = 0.0 if not np.isfinite(inj) else max(0.0, float(inj))
    fat = 0.0 if not np.isfinite(fat) else max(0.0, float(fat))
    risk = float(
        np.tanh((np.log1p(prop) + 0.6 * np.log1p(inj * 25000) + 0.9 * np.log1p(fat * 400000)) / 12.0)
    )
    return max(0.0, min(1.0, risk))


def train_baseline(con: duckdb.DuckDBPyConnection, *, artifacts_dir: Path) -> TrainResult:
    df = con.execute(
        f"SELECT {', '.join(FEATURE_COLS + TARGET_COLS)} FROM train_matrix;"
    ).df()

    X = df[FEATURE_COLS].to_numpy(dtype=np.float32)
    y = df[TARGET_COLS].to_numpy(dtype=np.float64)
    y = _log1p_targets(y)

    base = HistGradientBoostingRegressor(
        learning_rate=0.08,
        max_depth=6,
        max_iter=250,
        l2_regularization=0.0,
        random_state=42,
    )
    model = MultiOutputRegressor(base)
    model.fit(X, y)

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "baseline_model.joblib"
    joblib.dump(
        {
            "model": model,
            "feature_cols": FEATURE_COLS,
            "target_cols": TARGET_COLS,
            "transform": "log1p",
        },
        out_path,
    )
    return TrainResult(model_path=out_path, rows=int(len(df)))


def load_model(model_path: Path):
    bundle = joblib.load(model_path)
    return bundle["model"], bundle["feature_cols"], bundle["target_cols"], bundle.get("transform")


def predict_next_month(
    con: duckdb.DuckDBPyConnection,
    *,
    model_path: Path,
    year: int,
    month: int,
) -> list[dict]:
    model, feature_cols, target_cols, transform = load_model(model_path)

    df = con.execute(
        f"""
        SELECT
          geoid,
          "STATE" AS state,
          county,
          {', '.join(feature_cols)}
        FROM train_matrix
        WHERE year = ? AND month = ?;
        """,
        [year, month],
    ).df()

    if df.empty:
        return []

    X = df[feature_cols].to_numpy(dtype=np.float32)
    yhat = model.predict(X)
    if transform == "log1p":
        yhat = _expm1_targets(yhat)

    out = []
    for i in range(len(df)):
        prop, crop, inj, fat = [float(v) for v in yhat[i]]
        risk = compute_risk_score(prop, crop, inj, fat)
        state_name = str(df.iloc[i]["state"])
        state = _STATE_ABBR.get(state_name.upper(), state_name)
        out.append(
            {
                "geoid": str(df.iloc[i]["geoid"]),
                "state": state,
                "county": str(df.iloc[i]["county"]),
                "risk_score": max(0.0, min(1.0, risk)),
                "expected_property_damage_usd": max(0.0, prop),
                "expected_crop_damage_usd": max(0.0, crop),
                "expected_injuries": max(0.0, inj),
                "expected_fatalities": max(0.0, fat),
            }
        )
    return out

