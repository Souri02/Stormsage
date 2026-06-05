from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    ok: bool = True
    service: str
    device: Literal["cpu", "cuda"]
    cuda_available: bool


class ForecastRequest(BaseModel):
    year: int = Field(..., ge=1950, le=2100)
    month: int = Field(..., ge=1, le=12)
    state: str | None = Field(None, description="2-letter state code (optional).")


class CountyForecast(BaseModel):
    geoid: str
    state: str
    county: str
    risk_score: float
    expected_property_damage_usd: float
    expected_crop_damage_usd: float
    expected_injuries: float
    expected_fatalities: float
    property_value_usd: float | None = None
    value_at_risk_usd: float | None = None
    damage_pct_of_home_value: float | None = None


class ForecastResponse(BaseModel):
    year: int
    month: int
    model: str
    items: list[CountyForecast]


class SitrepRequest(BaseModel):
    style: Literal["eoc", "insurance", "public"] = "eoc"
    year: int = Field(..., ge=1950, le=2100)
    month: int = Field(..., ge=1, le=12)
    mode: Literal["snapshot", "outlook"] = "snapshot"
    geoid: str | None = Field(None, description="Selected county FIPS (optional).")
    state: str | None = Field(None, description="2-letter state filter (optional).")
    base_year: int | None = Field(None, ge=1950, le=2100)
    target_year: int | None = Field(None, ge=1950, le=2100, description="Outlook year on the slider.")


class SitrepSection(BaseModel):
    title: str
    bullets: list[str]
    citations: list[str] = Field(
        default_factory=list,
        description="Evidence pointers like 'StormEvents_details:EVENT_ID=12345'.",
    )


class SitrepResponse(BaseModel):
    summary: str
    sections: list[SitrepSection]
    citations: list[str]


class IngestRequest(BaseModel):
    year: int | None = Field(None, ge=1950, le=2100, description="Single year to ingest.")
    start_year: int | None = Field(None, ge=1950, le=2100, description="Inclusive range start.")
    end_year: int | None = Field(None, ge=1950, le=2100, description="Inclusive range end.")
    years: list[int] | None = Field(None, description="Explicit list of years to ingest.")
    created: str | None = Field(None, description="Optional NOAA export stamp; auto-detected if omitted.")
    mirror: bool = Field(False, description="Use the NCDC mirror host.")
    append: bool = Field(True, description="Merge into existing county_monthly instead of replacing.")


class IngestResponse(BaseModel):
    years_ingested: list[int]
    files: dict[int, dict[str, str]]
    features_table: str
    feature_rows: int


class YearCatalogEntry(BaseModel):
    year: int
    created: str


class AvailableYearsResponse(BaseModel):
    source: str
    count: int
    min_year: int
    max_year: int
    years: list[YearCatalogEntry]


class DatasetStatusResponse(BaseModel):
    features_table: str
    ingested_years: list[int]
    feature_rows: int
    train_rows: int
    model_trained: bool
    horizon_model_trained: bool = False


class TrainRequest(BaseModel):
    pass


class TrainResponse(BaseModel):
    artifact_path: str
    rows: int
    horizon_artifact_path: str | None = None
    horizon_rows: int | None = None


class HorizonForecastRequest(BaseModel):
    month: int = Field(..., ge=1, le=12)
    horizon_years: int = Field(10, ge=1, le=30)
    base_year: int | None = Field(
        None,
        ge=1950,
        le=2100,
        description="Last historical year; forecast runs base_year+1 … base_year+horizon_years.",
    )
    state: str | None = Field(None, description="2-letter state code (optional).")


class HorizonSnapshot(BaseModel):
    year: int
    month: int
    items: list[CountyForecast]


class HorizonForecastResponse(BaseModel):
    month: int
    horizon_years: int
    base_year: int
    start_year: int
    end_year: int
    model: str
    snapshots: list[HorizonSnapshot]

