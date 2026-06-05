# StormSage

**StormSage** is a local-first extreme-weather intelligence platform that turns decades of official NOAA Storm Events data into **county-level impact forecasts**, **interactive risk maps** and **evidence-grounded situation reports** for emergency management, insurance analytics and resilience planning.

## What problem it solves

Severe weather causes billions in damage every year, but situational awareness is often fragmented across spreadsheets, PDFs and ad-hoc dashboards. StormSage unifies historical storm impacts into a single pipeline so you can:

- See **which counties are likely to face elevated risk** next month or across a **10-year outlook** for any calendar month
- Explore results on an **interactive U.S. map** with intuitive heat colors
- Drill into **high-risk counties** with map ↔ chart linking
- Generate **structured Situation Reports (SitReps)** with citation-style evidence pointers (GenAI-ready)

## What I built (current capabilities)

| Layer | Capability |
|--------|------------|
| **Data** | Ingest NOAA NCEI Storm Events bulk CSVs (1950–present; project configured for **2005–2025**) into DuckDB |
| **Features** | County-month aggregates (events, damages, injuries, fatalities) + lag/rolling training matrix |
| **Model** | Baseline next-month regressor + **10-year horizon model** (month-specific county risk outlook) |
| **API** | FastAPI: ingest, train, forecast, **`/forecast/horizon`**, SitRep, year catalog, dataset status |
| **UI** | React dashboard: map heatmap, **10-year outlook slider**, trajectory chart, month/year controls, county selection |
| **Compute** | GPU when available via `torch.cuda.is_available()`, automatic CPU fallback |

## Architecture (high level)

```text
NOAA Storm Events CSV  →  DuckDB (county_monthly)  →  train_matrix
                              ↓                              ↓
                    baseline model (next month)    horizon model (10-year, by month)
                              ↓                              ↓
                    FastAPI /forecast          FastAPI /forecast/horizon
                              ↓                              ↓
              React map + chart + SitRep panel (snapshot or outlook mode)
```

## Quickstart

### Backend (Python)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# Starts API on :8010 (auto-stops any old process on that port)
.\scripts\serve.ps1
```

Ingest and train (example: 2005–2025):

```powershell
.\scripts\ingest_range.ps1 -StartYear 2005 -EndYear 2025
```

API docs: `http://127.0.0.1:8010/docs`

### Frontend (React)

```powershell
cd frontend
npm install
```

Ensure `frontend/.env` contains:

```env
VITE_API_BASE=http://localhost:8010
```

```powershell
npm run dev
```

Open the dashboard: `http://localhost:5173`

If **10-year outlook** shows `API error 404`, the API process is an older build — restart it:

```powershell
cd backend
.\scripts\serve.ps1
```

Then restart the frontend (`npm run dev`) so the Vite `/api` proxy picks up the backend.

## Using the dashboard

### Historical snapshot
1. Select **Historical snapshot**, then choose **Year** and **Month**.
2. The map shows county **risk heat** for that period; the bar chart lists the top 15 counties.

### 10-year outlook (predictive)
1. Select **10-year outlook** and pick a **Month** (January–December).
2. Use the **Outlook year** slider (e.g. 2026–2035) to animate county risk on the map for that same month across the decade.
3. The line chart shows a **10-year risk trajectory** for the selected county, or the national average until you click a county.
4. Run `POST /train` after ingest so both **baseline** and **horizon** models are trained (`horizon_model.joblib`).

### Map interaction
- Click a county on the map — it is outlined with a **gold border** (safe = dark blue, risky = orange, extreme = red on the heatmap).
- Use **Generate SitRep** for a structured report built from the **live model output** for the selected period and county — aggregate property exposure, value-at-risk, casualty estimates, and the top-risk counties. Pick the audience: **EOC** (Emergency Operations Center), **Insurance**, or **Public**.

## Property values & exposure (Zillow ZHVI)

StormSage joins **Zillow ZHVI** county home values (2005–2025) and forecasts each county's property value for **2026–2035** (per-county compound-growth / log-linear trend model). This powers **exposure metrics** that make storm damage comparable across counties:

- `damage_pct_of_home_value` — damage as a share of a typical home's value
- `value_at_risk_usd` — `risk_score × property_value` (risk-weighted home value exposed)

One-time data download (12 MB):

```powershell
cd backend
Invoke-WebRequest "https://files.zillowstatic.com/research/public_csvs/zhvi/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv" -OutFile "data\zillow\county_zhvi.csv"
```

`POST /train` ingests property values and caches the property-value forecast; the 10-year outlook then shows **home value** and **value at risk** for the selected county.

> Property values reflect the *typical home* (ZHVI), not total county real-estate stock. Damage figures are NOAA assessed, nominal (not inflation-adjusted).

## Tableau / BI export

Generate Tableau-ready CSVs (historical impacts + the 10-year forecast for all 12 months, **with property value + exposure**) from the warehouse:

```powershell
cd backend
.\.venv\Scripts\python scripts\export_tableau.py
```

Outputs land in `backend/exports/tableau/` (`stormsage_history.csv`, `stormsage_forecast.csv`, `stormsage_combined.csv`, `stormsage_county_summary.csv`). The `geoid` column is 5-digit county FIPS for direct map rendering. See `backend/exports/tableau/TABLEAU_GUIDE.md` for a full dashboard build walkthrough.

## Static site (GitHub Pages, no backend)

StormSage can run as a **fully static site** — no Python server required. Because every model output is deterministic, we precompute it into compact JSON that the frontend reads directly. All capabilities work: 10-year outlook, historical snapshots, property/exposure, county selection, charts, and SitReps (generated client-side).

### 1. Generate the static data (one-time, after training)

```powershell
cd backend
.\.venv\Scripts\python scripts\export_static_site.py
```

This writes ~19 MB into `frontend/public/data/` (`meta.json`, `counties.json`, `snapshot/<year>.json`, `horizon/<month>.json`).

### 2. Build / preview locally

```powershell
cd frontend
npm run build:static      # sets VITE_STATIC=1
npm run preview           # serves the static dist
```

### 3. Deploy to GitHub Pages

1. Make **this project folder** its own GitHub repository and push to `main`.
2. In the repo: **Settings → Pages → Build and deployment → Source = GitHub Actions**.
3. The included workflow (`.github/workflows/deploy-pages.yml`) builds with `VITE_BASE=/<repo>/` and publishes automatically.

Your site will be live at `https://<user>.github.io/<repo>/`. Re-run the generator and push whenever you re-train to refresh the data.

> The same frontend still runs against the live API locally (`npm run dev`); static mode only activates for the `build:static` build (`VITE_STATIC=1`).

## Data source

- [NOAA NCEI Storm Events Database](https://www.ncei.noaa.gov/stormevents/) — bulk CSV downloads under `csvfiles/`
- Backup mirror: `https://www1.ncdc.noaa.gov/pub/data/swdi/stormevents/csvfiles/`

## Project structure

```text
backend/          FastAPI, ingest, modeling, DuckDB artifacts
frontend/         React + MapLibre + Recharts UI
backend/scripts/  serve.ps1, ingest_range.ps1
```

## Roadmap (near-term)

- Retrieval-backed SitRep generation over ingested events
- SHAP / explainability per county forecast
- Optional multimodal evidence (NOAA storm photos)
- Short-horizon nowcast integration

## License / attribution

Using public NOAA data. Map tiles via MapLibre demo style; county boundaries via `us-atlas`.
