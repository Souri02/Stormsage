# StormSage — Tableau Dashboard Build Guide

These CSVs are exported from the StormSage DuckDB warehouse. Regenerate any time with:

```powershell
cd backend
.\.venv\Scripts\python scripts\export_tableau.py
```

## Files

| File | Grain | Use for |
|------|-------|---------|
| `stormsage_history.csv` | county × month, 2005–2025 | Historical impact trends, seasonality |
| `stormsage_forecast.csv` | county × month × 2026–2035 | 10-year predictive risk outlook |
| `stormsage_combined.csv` | history + forecast stacked (`period_type`) | Single timeline: past → projected |
| `stormsage_county_summary.csv` | one row per county | Map ranking, risk trend (forecast − history) |

## Key fields

- **`geoid`** — 5-digit county FIPS. In Tableau set its Geographic Role to **County (FIPS)** so the map renders automatically.
- **`risk_score`** — 0–1 model risk (use as color).
- **`risk_band`** — Safe / Elevated / Moderate / High / Extreme (categorical color).
- **`period_type`** — `Historical` vs `Forecast` (drives the timeline split).
- **`date`** — month start date (use for continuous time axis).
- **`risk_trend`** (summary only) — forecast avg risk minus historical avg risk; positive = worsening.

### Property value & exposure (Zillow ZHVI)

- **`property_value_usd`** — typical county home value. History = actual Zillow ZHVI (annual avg); forecast = projected via per-county compound growth (CAGR). Blank for counties with no Zillow coverage (e.g. some Alaska boroughs).
- **`damage_pct_of_home_value`** — storm property damage ÷ typical home value × 100. Makes damage comparable across rich/poor counties.
- **`homes_equivalent_damage`** — damage ÷ home value (≈ "how many typical homes' worth of damage").
- **`value_at_risk_usd`** — `risk_score × property_value_usd`: risk-weighted home value exposed.
- Summary file also has **`property_value_2025_usd`**, **`property_value_2035_usd`**, **`property_value_growth_pct`**, and **`forecast_total_value_at_risk_usd`**.

> Note: `property_value_usd` is the *typical home* value, not total county real-estate stock. Read exposure metrics on a per-typical-home basis.

## One-time setup in Tableau

1. **Connect → Text file** → select the CSV(s). Add all four on the data-source tab if you want one workbook.
2. Right-click **`geoid`** → *Geographic Role* → **County / FIPS**. (Keep it a string dimension; do not let Tableau sum it.)
3. Make a custom diverging color palette for risk to match the app:
   - **Dark blue `#1e3a8a` (safe) → dark yellow `#ca8a04` → orange `#ea580c` → red `#b91c1c` (extreme)**.

## Recommended dashboard (4 views + filters)

### Sheet 1 — "10-Year Risk Map" (hero)
- Source: `stormsage_forecast.csv` (or `combined`).
- Marks: **Map (filled)**, `geoid` on detail.
- Color: `AVG(risk_score)` with the blue→red palette.
- **Pages shelf:** drop `year` → gives a play/animate control to watch risk evolve 2026→2035.
- Filter: `month_name` (single-value dropdown) so users pick the month, matching the app.

### Sheet 2 — "Risk Trajectory" (line)
- Source: `combined`.
- Columns: `date` (continuous, exact date → month). Rows: `AVG(risk_score)`.
- Color by `period_type` (Historical solid, Forecast dashed via a second measure or color).
- Add a reference line at the 2025/2026 boundary to mark "forecast starts".

### Sheet 3 — "Top Counties at Risk" (bar)
- Source: `stormsage_county_summary.csv`.
- Rows: `county` + `state`. Columns: `forecast_avg_risk`. Sort descending, filter **Top 15** by forecast risk.
- Color by `risk_trend` (red = rising risk) to highlight the most rapidly worsening counties — this is the "impact" hook.

### Sheet 4 — "Impact KPIs" (BANs)
- Source: `combined`. Big Aggregate Numbers:
  - `SUM(property_damage_usd)` (split Historical vs Forecast via `period_type`),
  - `SUM(fatalities)`, `SUM(injuries)`, `SUM(event_count)` (history).

### Sheet 5 — "Value at Risk" (exposure, the money shot)
- Source: `stormsage_forecast.csv` or `summary`.
- Map or bar of **`value_at_risk_usd`** (or `forecast_total_value_at_risk_usd` from summary) — shows *dollars of home value exposed*, not just abstract risk.
- Alt view: bar of **`damage_pct_of_home_value`** to rank counties where storms hurt most relative to local wealth.
- Dual-axis option: `property_value_usd` (line, 2026→2035) vs `value_at_risk_usd` (bars) for a selected county.

### Assemble the dashboard
- Layout: hero **map top-left (large)**, **KPIs across the top**, **trajectory line bottom-left**, **top-counties bar right**.
- Add a **Filter action**: clicking a county on the map filters the line + bar to that county (Dashboard → Actions → Filter → on Select, source = map).
- Add `month_name` and `year` as dashboard-level filters applied to all sheets.

## Storytelling tips for impact
- Title it with a finding, e.g. *"Gulf-Coast counties face 30%+ higher storm risk by 2035."*
- Use the **`risk_trend`** field to call out counties moving from Moderate → Extreme.
- Animate the map with the **Pages** shelf on `year` for a striking presentation.
