from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.core.compute import get_compute
from app.core.paths import artifacts_dir, data_dir, duckdb_path
from app.schemas import (
    AvailableYearsResponse,
    DatasetStatusResponse,
    ForecastRequest,
    ForecastResponse,
    HealthResponse,
    HorizonForecastRequest,
    HorizonForecastResponse,
    HorizonSnapshot,
    IngestRequest,
    IngestResponse,
    SitrepRequest,
    SitrepResponse,
    TrainRequest,
    TrainResponse,
    YearCatalogEntry,
)
from app.services.demo_data import demo_county_forecast
from app.services.features import build_monthly_county_agg, build_training_matrix
from app.services.horizon import (
    predict_horizon,
    predict_horizon_seasonal_fallback,
    train_horizon_model,
)
from app.services.modeling import predict_next_month, train_baseline
from app.services.property import (
    load_property_forecast,
    load_property_values_for_year,
    save_property_forecast,
)


def _enrich_with_property(items: list[dict], values: dict[str, float]) -> None:
    """Attach property value + exposure metrics in place (where coverage exists)."""
    if not values:
        return
    for item in items:
        pv = values.get(str(item["geoid"]))
        if pv:
            item["property_value_usd"] = pv
            item["value_at_risk_usd"] = float(item["risk_score"]) * pv
            dmg = float(item.get("expected_property_damage_usd", 0.0))
            item["damage_pct_of_home_value"] = (dmg / pv) * 100.0
from app.services.noaa_download import (
    NCEI_BASE,
    NCDC_MIRROR_BASE,
    download_year_bundle,
    download_years_bundle,
    list_available_years,
)
from app.services.sitrep import generate_sitrep
from app.services.warehouse import Warehouse, init_schema
from app.settings import settings


app = FastAPI(title=settings.project_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    c = get_compute()
    return HealthResponse(
        ok=True,
        service=settings.project_name,
        device=c.device,  # type: ignore[arg-type]
        cuda_available=c.cuda_available,
    )


@app.get("/capabilities")
def capabilities() -> dict:
    """Lightweight route probe for the UI (horizon outlook requires horizon-v1)."""
    return {
        "forecast": True,
        "forecast_horizon": True,
        "horizon_model": (artifacts_dir() / "horizon_model.joblib").exists(),
        "baseline_model": (artifacts_dir() / "baseline_model.joblib").exists(),
    }


@app.post("/forecast", response_model=ForecastResponse)
def forecast(req: ForecastRequest) -> ForecastResponse:
    wh = Warehouse(db_path=duckdb_path())
    with wh.connect() as con:
        init_schema(con)
        model_path = artifacts_dir() / "baseline_model.joblib"
        if model_path.exists():
            items = predict_next_month(con, model_path=model_path, year=req.year, month=req.month)
            if req.state:
                st = req.state.upper()
                items = [x for x in items if x["state"] == st]
            _enrich_with_property(items, load_property_values_for_year(con, req.year))
            return ForecastResponse(year=req.year, month=req.month, model="baseline-v1", items=items)  # type: ignore[arg-type]

    items = demo_county_forecast(req.year, req.month, state=req.state)
    return ForecastResponse(year=req.year, month=req.month, model="demo-v0 (train to enable)", items=items)


@app.post("/forecast/horizon", response_model=HorizonForecastResponse)
def forecast_horizon(req: HorizonForecastRequest) -> HorizonForecastResponse:
    wh = Warehouse(db_path=duckdb_path())
    horizon_path = artifacts_dir() / "horizon_model.joblib"
    with wh.connect() as con:
        init_schema(con)
        if "county_monthly" not in {r[0] for r in con.execute("SHOW TABLES;").fetchall()}:
            raise HTTPException(status_code=400, detail="No ingested data. Run POST /ingest first.")

        base_year = req.base_year
        if base_year is None:
            base_year = int(con.execute("SELECT MAX(year) FROM county_monthly;").fetchone()[0])

        if horizon_path.exists():
            snapshots = predict_horizon(
                con,
                model_path=horizon_path,
                month=req.month,
                horizon_years=req.horizon_years,
                base_year=base_year,
            )
            model_name = "horizon-v1"
        else:
            snapshots = predict_horizon_seasonal_fallback(
                con,
                month=req.month,
                horizon_years=req.horizon_years,
                base_year=base_year,
            )
            model_name = "horizon-seasonal (train for ML outlook)"

        if req.state:
            st = req.state.upper()
            for snap in snapshots:
                snap["items"] = [x for x in snap["items"] if x["state"] == st]

    prop_lookup = load_property_forecast(artifacts_dir())
    if prop_lookup:
        for snap in snapshots:
            yr = int(snap["year"])
            for item in snap["items"]:
                pv = prop_lookup.get((str(item["geoid"]), yr))
                if pv:
                    item["property_value_usd"] = pv
                    item["value_at_risk_usd"] = float(item["risk_score"]) * pv
                    dmg = float(item.get("expected_property_damage_usd", 0.0))
                    item["damage_pct_of_home_value"] = (dmg / pv) * 100.0

    if not snapshots:
        raise HTTPException(status_code=400, detail="No forecast rows for that month.")

    start_year = snapshots[0]["year"]
    end_year = snapshots[-1]["year"]
    return HorizonForecastResponse(
        month=req.month,
        horizon_years=req.horizon_years,
        base_year=base_year,
        start_year=start_year,
        end_year=end_year,
        model=model_name,
        snapshots=[HorizonSnapshot(**s) for s in snapshots],  # type: ignore[arg-type]
    )


_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


@app.post("/sitrep", response_model=SitrepResponse)
def sitrep(req: SitrepRequest) -> SitrepResponse:
    wh = Warehouse(db_path=duckdb_path())
    with wh.connect() as con:
        init_schema(con)
        if "county_monthly" not in {r[0] for r in con.execute("SHOW TABLES;").fetchall()}:
            raise HTTPException(status_code=400, detail="No ingested data. Run POST /ingest first.")
        base_year = req.base_year or int(con.execute("SELECT MAX(year) FROM county_monthly;").fetchone()[0])
        month_label = _MONTH_NAMES[req.month - 1]

        if req.mode == "outlook":
            horizon_path = artifacts_dir() / "horizon_model.joblib"
            if horizon_path.exists():
                snaps = predict_horizon(
                    con, model_path=horizon_path, month=req.month, horizon_years=10, base_year=base_year
                )
                model_name = "horizon-v1"
            else:
                snaps = predict_horizon_seasonal_fallback(
                    con, month=req.month, horizon_years=10, base_year=base_year
                )
                model_name = "horizon-seasonal"
            target = req.target_year or snaps[0]["year"]
            snap = next((s for s in snaps if s["year"] == target), snaps[0])
            items = snap["items"]
            prop_lookup = load_property_forecast(artifacts_dir())
            _enrich_with_property(
                items, {g: pv for (g, y), pv in prop_lookup.items() if y == int(snap["year"])}
            )
            period_label = f"{month_label} {snap['year']} (projected)"
        else:
            model_path = artifacts_dir() / "baseline_model.joblib"
            if model_path.exists():
                items = predict_next_month(con, model_path=model_path, year=req.year, month=req.month)
                model_name = "baseline-v1"
            else:
                items = demo_county_forecast(req.year, req.month, state=req.state)
                model_name = "demo-v0"
            _enrich_with_property(items, load_property_values_for_year(con, req.year))
            period_label = f"{month_label} {req.year}"

        if req.state:
            st = req.state.upper()
            items = [x for x in items if x["state"] == st]

    return generate_sitrep(
        items,
        style=req.style,
        period_label=period_label,
        mode=req.mode,
        selected_geoid=req.geoid,
        model_name=model_name,
    )


def _resolve_ingest_years(req: IngestRequest) -> list[int]:
    if req.years:
        return sorted(set(req.years))
    if req.start_year is not None or req.end_year is not None:
        start = req.start_year if req.start_year is not None else req.end_year
        end = req.end_year if req.end_year is not None else req.start_year
        if start is None or end is None:
            raise ValueError("Provide both start_year and end_year for a range ingest.")
        if start > end:
            start, end = end, start
        return list(range(start, end + 1))
    if req.year is not None:
        return [req.year]
    raise ValueError("Provide year, years, or start_year/end_year.")


@app.get("/years/available", response_model=AvailableYearsResponse)
def years_available(mirror: bool = False) -> AvailableYearsResponse:
    catalog = list_available_years(use_mirror=mirror)
    entries = [YearCatalogEntry(year=y, created=c) for y, c in catalog.items()]
    return AvailableYearsResponse(
        source=NCDC_MIRROR_BASE if mirror else NCEI_BASE,
        count=len(entries),
        min_year=entries[0].year,
        max_year=entries[-1].year,
        years=entries,
    )


@app.get("/years/ingested", response_model=DatasetStatusResponse)
def years_ingested() -> DatasetStatusResponse:
    wh = Warehouse(db_path=duckdb_path())
    with wh.connect() as con:
        init_schema(con)
        tables = {r[0] for r in con.execute("SHOW TABLES;").fetchall()}
        if "county_monthly" not in tables:
            return DatasetStatusResponse(
                features_table="county_monthly",
                ingested_years=[],
                feature_rows=0,
                train_rows=0,
                model_trained=(artifacts_dir() / "baseline_model.joblib").exists(),
                horizon_model_trained=(artifacts_dir() / "horizon_model.joblib").exists(),
            )
        ingested = [int(r[0]) for r in con.execute("SELECT DISTINCT year FROM county_monthly ORDER BY 1;").fetchall()]
        feature_rows = int(con.execute("SELECT COUNT(*) FROM county_monthly;").fetchone()[0])
        train_rows = int(con.execute("SELECT COUNT(*) FROM train_matrix;").fetchone()[0]) if "train_matrix" in tables else 0
    return DatasetStatusResponse(
        features_table="county_monthly",
        ingested_years=ingested,
        feature_rows=feature_rows,
        train_rows=train_rows,
        model_trained=(artifacts_dir() / "baseline_model.joblib").exists(),
        horizon_model_trained=(artifacts_dir() / "horizon_model.joblib").exists(),
    )


@app.post("/ingest", response_model=IngestResponse)
def ingest(req: IngestRequest) -> IngestResponse:
    try:
        years = _resolve_ingest_years(req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    raw_dir = data_dir() / "noaa"

    if len(years) == 1 and req.created:
        files_map = {
            years[0]: download_year_bundle(
                raw_dir, year=years[0], created=req.created, use_mirror=req.mirror
            )
        }
    else:
        files_map = download_years_bundle(raw_dir, years, use_mirror=req.mirror)

    wh = Warehouse(db_path=duckdb_path())
    with wh.connect() as con:
        init_schema(con)
        res = None
        for i, year in enumerate(years):
            res = build_monthly_county_agg(
                con,
                details_csv_gz=Path(files_map[year]["details"]),
                append=req.append or i > 0,
            )
        assert res is not None
        build_training_matrix(con, src_table=res.table)

    return IngestResponse(
        years_ingested=years,
        files=files_map,
        features_table=res.table,
        feature_rows=res.rows,
    )


@app.post("/train", response_model=TrainResponse)
def train(_: TrainRequest) -> TrainResponse:
    wh = Warehouse(db_path=duckdb_path())
    with wh.connect() as con:
        init_schema(con)
        tr = train_baseline(con, artifacts_dir=artifacts_dir())
        hz = train_horizon_model(con, artifacts_dir=artifacts_dir())
        if "property_values" in {r[0] for r in con.execute("SHOW TABLES;").fetchall()}:
            save_property_forecast(
                con, artifacts_dir=artifacts_dir(), base_year=hz.base_year, horizon_years=10
            )
    return TrainResponse(
        artifact_path=str(tr.model_path),
        rows=tr.rows,
        horizon_artifact_path=str(hz.model_path),
        horizon_rows=hz.rows,
    )

