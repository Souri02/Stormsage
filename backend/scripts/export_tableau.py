"""
Export StormSage data into Tableau-ready CSVs.

Produces (in <backend>/exports/tableau/):
  - stormsage_history.csv     county-month historical impacts (2005-2025) + risk score
  - stormsage_forecast.csv    10-year forecast for ALL 12 months (horizon model)
  - stormsage_combined.csv     history + forecast stacked, with period_type flag
  - stormsage_county_summary.csv  one row per county (totals, averages, trend)

FIPS column `geoid` (5 digits) maps directly to Tableau's County geographic role.

Run:
    cd backend
    .\.venv\Scripts\python scripts\export_tableau.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Allow running as a loose script: add backend root to path.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.paths import artifacts_dir, duckdb_path  # noqa: E402
from app.services.horizon import predict_horizon, predict_horizon_seasonal_fallback  # noqa: E402
from app.services.modeling import _STATE_ABBR, compute_risk_score  # noqa: E402
from app.services.property import forecast_property_values, ingest_property_values  # noqa: E402
from app.services.warehouse import Warehouse, init_schema  # noqa: E402

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

HORIZON_YEARS = 10
HISTORY_END = 2025
ZILLOW_CSV = BACKEND_ROOT / "data" / "zillow" / "county_zhvi.csv"


def add_exposure(df: pd.DataFrame) -> pd.DataFrame:
    """Add property-relative exposure metrics. Requires property_value_usd column."""
    pv = df["property_value_usd"]
    dmg = df["property_damage_usd"].fillna(0)
    df["homes_equivalent_damage"] = (dmg / pv).where(pv > 0)
    df["damage_pct_of_home_value"] = (dmg / pv * 100).where(pv > 0)
    df["value_at_risk_usd"] = (df["risk_score"] * pv).where(pv > 0)
    return df


def _risk_band(score: float) -> str:
    if score >= 0.8:
        return "Extreme"
    if score >= 0.6:
        return "High"
    if score >= 0.4:
        return "Moderate"
    if score >= 0.2:
        return "Elevated"
    return "Safe"


def _state_abbr(name: str) -> str:
    return _STATE_ABBR.get(str(name).upper(), str(name))


def export_history(con, prop_hist: pd.DataFrame) -> pd.DataFrame:
    df = con.execute(
        """
        SELECT
          geoid, "STATE" AS state, county, year, month,
          event_count, injuries, fatalities,
          property_damage_usd, crop_damage_usd
        FROM county_monthly
        ORDER BY year, month, geoid;
        """
    ).df()

    df["state"] = df["state"].apply(_state_abbr)
    df["risk_score"] = [
        compute_risk_score(p, c, i, f)
        for p, c, i, f in zip(
            df["property_damage_usd"], df["crop_damage_usd"], df["injuries"], df["fatalities"]
        )
    ]
    df["risk_band"] = df["risk_score"].apply(_risk_band)
    df["month_name"] = df["month"].apply(lambda m: MONTH_NAMES[int(m) - 1])
    df["date"] = pd.to_datetime(
        dict(year=df["year"], month=df["month"], day=1)
    )
    df["period_type"] = "Historical"
    df = df.merge(prop_hist[["geoid", "year", "property_value_usd"]], on=["geoid", "year"], how="left")
    df = add_exposure(df)
    return df


def export_forecast(con, prop_forecast: pd.DataFrame) -> pd.DataFrame:
    horizon_path = artifacts_dir() / "horizon_model.joblib"
    base_year = int(con.execute("SELECT MAX(year) FROM county_monthly;").fetchone()[0])
    use_model = horizon_path.exists()

    frames: list[pd.DataFrame] = []
    for month in range(1, 13):
        if use_model:
            snaps = predict_horizon(
                con, model_path=horizon_path, month=month,
                horizon_years=HORIZON_YEARS, base_year=base_year,
            )
        else:
            snaps = predict_horizon_seasonal_fallback(
                con, month=month, horizon_years=HORIZON_YEARS, base_year=base_year,
            )
        for snap in snaps:
            sub = pd.DataFrame(snap["items"])
            sub["year"] = snap["year"]
            sub["month"] = month
            frames.append(sub)

    df = pd.concat(frames, ignore_index=True)
    df = df.rename(
        columns={
            "expected_property_damage_usd": "property_damage_usd",
            "expected_crop_damage_usd": "crop_damage_usd",
            "expected_injuries": "injuries",
            "expected_fatalities": "fatalities",
        }
    )
    df["event_count"] = np.nan
    df["risk_band"] = df["risk_score"].apply(_risk_band)
    df["month_name"] = df["month"].apply(lambda m: MONTH_NAMES[int(m) - 1])
    df["date"] = pd.to_datetime(dict(year=df["year"], month=df["month"], day=1))
    df["period_type"] = "Forecast"
    df["model"] = "horizon-v1" if use_model else "horizon-seasonal"
    df = df.merge(
        prop_forecast.rename(columns={"zhvi_forecast": "property_value_usd"})[
            ["geoid", "year", "property_value_usd"]
        ],
        on=["geoid", "year"],
        how="left",
    )
    df = add_exposure(df)
    return df


def build_summary(history: pd.DataFrame, forecast: pd.DataFrame) -> pd.DataFrame:
    hist = (
        history.groupby(["geoid", "state", "county"], as_index=False)
        .agg(
            hist_total_property_usd=("property_damage_usd", "sum"),
            hist_total_crop_usd=("crop_damage_usd", "sum"),
            hist_total_injuries=("injuries", "sum"),
            hist_total_fatalities=("fatalities", "sum"),
            hist_total_events=("event_count", "sum"),
            hist_avg_risk=("risk_score", "mean"),
            hist_peak_risk=("risk_score", "max"),
        )
    )
    fc = (
        forecast.groupby(["geoid"], as_index=False)
        .agg(
            forecast_avg_risk=("risk_score", "mean"),
            forecast_peak_risk=("risk_score", "max"),
            forecast_total_property_usd=("property_damage_usd", "sum"),
            forecast_total_value_at_risk_usd=("value_at_risk_usd", "sum"),
        )
    )
    pv_last = (
        history.sort_values("year").groupby("geoid", as_index=False).agg(
            property_value_2025_usd=("property_value_usd", "last")
        )
    )
    pv_2035 = (
        forecast[forecast["year"] == forecast["year"].max()]
        .groupby("geoid", as_index=False)
        .agg(property_value_2035_usd=("property_value_usd", "first"))
    )
    summary = hist.merge(fc, on="geoid", how="left")
    summary = summary.merge(pv_last, on="geoid", how="left")
    summary = summary.merge(pv_2035, on="geoid", how="left")
    summary["risk_trend"] = summary["forecast_avg_risk"] - summary["hist_avg_risk"]
    summary["property_value_growth_pct"] = (
        (summary["property_value_2035_usd"] / summary["property_value_2025_usd"] - 1) * 100
    )
    summary["risk_band"] = summary["forecast_peak_risk"].fillna(summary["hist_peak_risk"]).apply(_risk_band)
    return summary.sort_values("forecast_avg_risk", ascending=False)


def main() -> None:
    out_dir = BACKEND_ROOT / "exports" / "tableau"
    out_dir.mkdir(parents=True, exist_ok=True)

    cols = [
        "geoid", "state", "county", "date", "year", "month", "month_name",
        "period_type", "risk_score", "risk_band",
        "property_damage_usd", "crop_damage_usd", "injuries", "fatalities", "event_count",
        "property_value_usd", "homes_equivalent_damage", "damage_pct_of_home_value",
        "value_at_risk_usd",
    ]

    base_year = HISTORY_END
    with Warehouse(db_path=duckdb_path()).connect() as con:
        init_schema(con)
        tables = {r[0] for r in con.execute("SHOW TABLES;").fetchall()}
        if "county_monthly" not in tables:
            raise SystemExit("No data ingested. Run ingest first (scripts/ingest_range.ps1).")

        base_year = int(con.execute("SELECT MAX(year) FROM county_monthly;").fetchone()[0])

        if "property_values" not in tables:
            if not ZILLOW_CSV.exists():
                raise SystemExit(f"Property data missing. Download Zillow ZHVI to {ZILLOW_CSV}")
            res = ingest_property_values(con, csv_path=ZILLOW_CSV)
            print(f"Ingested property values: {res.counties} counties, {res.annual_rows} rows")

        prop_hist = con.execute(
            'SELECT geoid, year, zhvi AS property_value_usd FROM property_values;'
        ).df()
        prop_forecast = forecast_property_values(con, base_year=base_year, horizon_years=HORIZON_YEARS)

        history = export_history(con, prop_hist)
        forecast = export_forecast(con, prop_forecast)
        summary = build_summary(history, forecast)

    history_out = history[[c for c in cols]]
    forecast_cols = [c for c in cols if c != "event_count"] + ["model"]
    forecast_out = forecast[forecast_cols]
    combined = pd.concat([history_out, forecast[cols]], ignore_index=True)

    history_out.to_csv(out_dir / "stormsage_history.csv", index=False)
    forecast_out.to_csv(out_dir / "stormsage_forecast.csv", index=False)
    combined.to_csv(out_dir / "stormsage_combined.csv", index=False)
    summary.to_csv(out_dir / "stormsage_county_summary.csv", index=False)

    print(f"Exports written to: {out_dir}")
    print(f"  stormsage_history.csv         {len(history_out):>8,} rows")
    print(f"  stormsage_forecast.csv        {len(forecast_out):>8,} rows")
    print(f"  stormsage_combined.csv        {len(combined):>8,} rows")
    print(f"  stormsage_county_summary.csv  {len(summary):>8,} rows")


if __name__ == "__main__":
    main()
