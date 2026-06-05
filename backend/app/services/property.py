"""
Property-value ingest and forecasting (Zillow ZHVI).

Adds a real estate dimension to StormSage so storm damage can be expressed
relative to local home values (exposure / value-at-risk), and so property
values can be projected across the 10-year outlook.

Data: Zillow ZHVI county-level "typical home value" (smoothed, seasonally
adjusted). FIPS geoid = StateCodeFIPS(2) + MunicipalCodeFIPS(3).

Price model: per-county log-linear (compound annual growth) fit on annual
ZHVI. log(value) ~ year  ->  slope is the log growth rate; CAGR = exp(slope)-1.
Counties with too little history fall back to the national CAGR.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

HISTORY_START = 2005
HISTORY_END = 2025
TREND_LOOKBACK = 15  # years of history used to fit each county's growth rate


@dataclass(frozen=True)
class PropertyIngestResult:
    annual_rows: int
    counties: int
    min_year: int
    max_year: int


def ingest_property_values(
    con: duckdb.DuckDBPyConnection,
    *,
    csv_path: Path,
    start_year: int = HISTORY_START,
    end_year: int = HISTORY_END,
) -> PropertyIngestResult:
    """Melt wide Zillow ZHVI into annual county property values."""
    df = pd.read_csv(csv_path)

    meta = ["StateCodeFIPS", "MunicipalCodeFIPS", "RegionName", "State"]
    date_cols = [c for c in df.columns if c[:4].isdigit() and "-" in c]

    df["geoid"] = (
        df["StateCodeFIPS"].astype("Int64").astype(str).str.zfill(2)
        + df["MunicipalCodeFIPS"].astype("Int64").astype(str).str.zfill(3)
    )

    long = df.melt(
        id_vars=["geoid", "RegionName", "State"],
        value_vars=date_cols,
        var_name="date",
        value_name="zhvi",
    ).dropna(subset=["zhvi"])

    long["date"] = pd.to_datetime(long["date"])
    long["year"] = long["date"].dt.year
    long = long[(long["year"] >= start_year) & (long["year"] <= end_year)]

    annual = (
        long.groupby(["geoid", "State", "RegionName", "year"], as_index=False)
        .agg(zhvi=("zhvi", "mean"))
        .rename(columns={"State": "state", "RegionName": "county"})
    )
    annual["zhvi"] = annual["zhvi"].round(0)

    con.register("tmp_prop_annual", annual)
    con.execute(
        """
        CREATE OR REPLACE TABLE property_values AS
        SELECT geoid, state, county, year, zhvi FROM tmp_prop_annual;
        """
    )
    con.unregister("tmp_prop_annual")

    return PropertyIngestResult(
        annual_rows=int(len(annual)),
        counties=int(annual["geoid"].nunique()),
        min_year=int(annual["year"].min()),
        max_year=int(annual["year"].max()),
    )


def _fit_log_linear(years: np.ndarray, values: np.ndarray) -> tuple[float, float]:
    """Return (intercept, slope) of log(value) ~ year via OLS."""
    logv = np.log(np.clip(values, 1.0, None))
    slope, intercept = np.polyfit(years, logv, 1)
    return float(intercept), float(slope)


def forecast_property_values(
    con: duckdb.DuckDBPyConnection,
    *,
    base_year: int,
    horizon_years: int = 10,
) -> pd.DataFrame:
    """
    Project each county's ZHVI for base_year+1 .. base_year+horizon_years
    using a per-county compound annual growth rate (log-linear trend).
    Returns long DataFrame: geoid, state, county, year, zhvi_forecast, cagr.
    """
    hist = con.execute(
        "SELECT geoid, state, county, year, zhvi FROM property_values ORDER BY geoid, year;"
    ).df()
    if hist.empty:
        raise RuntimeError("property_values table is empty; run ingest_property_values first.")

    # National fallback growth rate (median across counties' log returns).
    nat = hist.groupby("year", as_index=False)["zhvi"].mean()
    _, nat_slope = _fit_log_linear(nat["year"].to_numpy(float), nat["zhvi"].to_numpy(float))
    nat_cagr = float(np.exp(nat_slope) - 1.0)

    rows: list[dict] = []
    for geoid, g in hist.groupby("geoid"):
        g = g.sort_values("year")
        g = g[g["year"] > g["year"].max() - TREND_LOOKBACK]
        state = g["state"].iloc[-1]
        county = g["county"].iloc[-1]
        last_year = int(g["year"].max())
        last_value = float(g["zhvi"].iloc[-1])

        if len(g) >= 4:
            intercept, slope = _fit_log_linear(g["year"].to_numpy(float), g["zhvi"].to_numpy(float))
            cagr = float(np.exp(slope) - 1.0)
            # Anchor projection on the actual last observed value, grow by CAGR.
        else:
            cagr = nat_cagr

        # Clamp to sane bounds so a noisy county can't explode or implode.
        cagr = max(-0.05, min(0.12, cagr))

        for h in range(1, horizon_years + 1):
            target_year = base_year + h
            years_from_last = target_year - last_year
            value = last_value * ((1.0 + cagr) ** years_from_last)
            rows.append(
                {
                    "geoid": geoid,
                    "state": state,
                    "county": county,
                    "year": target_year,
                    "zhvi_forecast": round(value, 0),
                    "cagr": round(cagr, 4),
                }
            )

    return pd.DataFrame(rows)


def save_property_forecast(
    con: duckdb.DuckDBPyConnection,
    *,
    artifacts_dir: Path,
    base_year: int,
    horizon_years: int = 10,
) -> Path:
    """Generate and cache the property-value forecast as an artifact for the API."""
    fc = forecast_property_values(con, base_year=base_year, horizon_years=horizon_years)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "property_forecast.csv"
    fc.to_csv(out_path, index=False)
    return out_path


def load_property_forecast(artifacts_dir: Path) -> dict[tuple[str, int], float]:
    """Return {(geoid, year): forecast home value} for fast API enrichment."""
    path = artifacts_dir / "property_forecast.csv"
    if not path.exists():
        return {}
    df = pd.read_csv(path, dtype={"geoid": str})
    return {
        (str(r.geoid), int(r.year)): float(r.zhvi_forecast)
        for r in df.itertuples(index=False)
    }


def load_property_values_for_year(con: duckdb.DuckDBPyConnection, year: int) -> dict[str, float]:
    """Actual Zillow home values by county for a given historical year.

    Falls back to the nearest available year if the exact year is missing.
    Returns {} if the property_values table does not exist.
    """
    tables = {r[0] for r in con.execute("SHOW TABLES;").fetchall()}
    if "property_values" not in tables:
        return {}
    rows = con.execute(
        """
        WITH ranked AS (
          SELECT geoid, zhvi, year,
                 ROW_NUMBER() OVER (PARTITION BY geoid ORDER BY ABS(year - ?)) AS rn
          FROM property_values
        )
        SELECT geoid, zhvi FROM ranked WHERE rn = 1;
        """,
        [year],
    ).fetchall()
    return {str(g): float(v) for g, v in rows if v is not None}
