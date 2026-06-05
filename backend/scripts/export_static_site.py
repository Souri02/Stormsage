"""
Generate a fully static dataset for the StormSage frontend (GitHub Pages).

Every model output is deterministic, so we precompute it once and write compact
columnar JSON into frontend/public/data/. The frontend in VITE_STATIC mode reads
these files instead of calling the FastAPI backend.

Layout (under frontend/public/data/):
  meta.json                  catalog: years, months, base/forecast years, counts
  counties.json              { geoid: [county, state] }  (shared lookup)
  snapshot/<year>.json       { "months": { "<m>": <block> } }   historical (baseline model)
  horizon/<month>.json       { "years": { "<y>": <block> } }     10-year outlook

Compact "block" (arrays, index-aligned):
  g  geoids
  r  risk_score * 1000  (int)
  pd expected property damage (int USD)
  cd expected crop damage (int USD)
  inj injuries * 100 (int)
  ft  fatalities * 100 (int)
  pv  property value (int USD or null)
  vr  value at risk (int USD or null)

Run:
    cd backend
    .\.venv\Scripts\python scripts\export_static_site.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.paths import artifacts_dir, duckdb_path  # noqa: E402
from app.services.horizon import predict_horizon, predict_horizon_seasonal_fallback  # noqa: E402
from app.services.modeling import predict_next_month  # noqa: E402
from app.services.property import (  # noqa: E402
    load_property_forecast,
    load_property_values_for_year,
)
from app.services.warehouse import Warehouse, init_schema  # noqa: E402

OUT_DIR = BACKEND_ROOT.parent / "frontend" / "public" / "data"
HORIZON_YEARS = 10

_county_lookup: dict[str, list[str]] = {}


def _i(v) -> int:
    try:
        if v is None or (isinstance(v, float) and not math.isfinite(v)):
            return 0
        return int(round(float(v)))
    except (TypeError, ValueError):
        return 0


def _enrich(items: list[dict], values: dict[str, float]) -> None:
    for item in items:
        pv = values.get(str(item["geoid"]))
        if pv:
            item["property_value_usd"] = pv
            item["value_at_risk_usd"] = float(item.get("risk_score", 0)) * pv


def build_block(items: list[dict]) -> dict:
    g, r, pd_, cd, inj, ft, pv, vr = [], [], [], [], [], [], [], []
    for it in items:
        geoid = str(it["geoid"])
        if geoid not in _county_lookup:
            _county_lookup[geoid] = [str(it.get("county", "")), str(it.get("state", ""))]
        g.append(geoid)
        r.append(_i(float(it.get("risk_score", 0)) * 1000))
        pd_.append(_i(it.get("expected_property_damage_usd", 0)))
        cd.append(_i(it.get("expected_crop_damage_usd", 0)))
        inj.append(_i(float(it.get("expected_injuries", 0)) * 100))
        ft.append(_i(float(it.get("expected_fatalities", 0)) * 100))
        pval = it.get("property_value_usd")
        pv.append(_i(pval) if pval else None)
        vrisk = it.get("value_at_risk_usd")
        vr.append(_i(vrisk) if vrisk else None)
    return {"g": g, "r": r, "pd": pd_, "cd": cd, "inj": inj, "ft": ft, "pv": pv, "vr": vr}


def _write_json(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "snapshot").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "horizon").mkdir(parents=True, exist_ok=True)

    baseline_path = artifacts_dir() / "baseline_model.joblib"
    horizon_path = artifacts_dir() / "horizon_model.joblib"
    prop_forecast = load_property_forecast(artifacts_dir())

    total_bytes = 0
    with Warehouse(db_path=duckdb_path()).connect() as con:
        init_schema(con)
        tables = {r[0] for r in con.execute("SHOW TABLES;").fetchall()}
        if "county_monthly" not in tables:
            raise SystemExit("No data ingested. Run ingest first.")

        years = [int(r[0]) for r in con.execute(
            "SELECT DISTINCT year FROM county_monthly ORDER BY 1;"
        ).fetchall()]
        base_year = years[-1]
        feature_rows = int(con.execute("SELECT COUNT(*) FROM county_monthly;").fetchone()[0])

        # --- Historical snapshots (baseline model), one file per year ---
        for yi, year in enumerate(years):
            prop_actual = load_property_values_for_year(con, year)
            months_obj: dict[str, dict] = {}
            for month in range(1, 13):
                if baseline_path.exists():
                    items = predict_next_month(con, model_path=baseline_path, year=year, month=month)
                else:
                    items = []
                _enrich(items, prop_actual)
                if items:
                    months_obj[str(month)] = build_block(items)
            b = _write_json(OUT_DIR / "snapshot" / f"{year}.json", {"months": months_obj})
            total_bytes += b
            print(f"  snapshot {year}: {len(months_obj)} months, {b/1024:.0f} KB  ({yi+1}/{len(years)})")

        # --- 10-year outlook (horizon model), one file per month ---
        start_year = base_year + 1
        end_year = base_year + HORIZON_YEARS
        for month in range(1, 13):
            if horizon_path.exists():
                snaps = predict_horizon(
                    con, model_path=horizon_path, month=month,
                    horizon_years=HORIZON_YEARS, base_year=base_year,
                )
                model_name = "horizon-v1"
            else:
                snaps = predict_horizon_seasonal_fallback(
                    con, month=month, horizon_years=HORIZON_YEARS, base_year=base_year,
                )
                model_name = "horizon-seasonal"
            years_obj: dict[str, dict] = {}
            for snap in snaps:
                yr = int(snap["year"])
                items = snap["items"]
                _enrich(items, {g: pv for (g, y), pv in prop_forecast.items() if y == yr})
                years_obj[str(yr)] = build_block(items)
            b = _write_json(OUT_DIR / "horizon" / f"{month}.json", {"years": years_obj})
            total_bytes += b
            print(f"  horizon month {month:>2}: {len(years_obj)} years, {b/1024:.0f} KB")

    # --- shared lookups + catalog ---
    total_bytes += _write_json(OUT_DIR / "counties.json", _county_lookup)
    meta = {
        "service": "StormSage",
        "years": years,
        "months": list(range(1, 13)),
        "base_year": base_year,
        "start_year": start_year,
        "end_year": end_year,
        "horizon_years": HORIZON_YEARS,
        "feature_rows": feature_rows,
        "counties": len(_county_lookup),
        "baseline_model": "baseline-v1" if baseline_path.exists() else "demo-v0",
        "horizon_model": model_name,
        "property_enabled": bool(prop_forecast),
        "source": {"min_year": 1950, "max_year": 2026, "count": 77},
    }
    total_bytes += _write_json(OUT_DIR / "meta.json", meta)

    print(f"\nStatic data written to: {OUT_DIR}")
    print(f"  counties: {len(_county_lookup):,}")
    print(f"  total size: {total_bytes/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
