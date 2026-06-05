import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import MapGL, { Layer, Source } from "react-map-gl/maplibre";
import type { MapLayerMouseEvent, MapRef } from "react-map-gl/maplibre";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import { CalendarRange, CloudLightning, Cpu, Gauge, Layers3, Loader2, ShieldAlert, TrendingUp } from "lucide-react";
import { feature as topojsonFeature } from "topojson-client";

import {
  getAvailableYears,
  getDatasetStatus,
  getHealth,
  postForecast,
  postHorizonForecast,
  postSitrep,
  type AvailableYears,
  type DatasetStatus,
  type Forecast,
  type HorizonForecast,
  type Sitrep
} from "../lib/api";
import { formatMoney, formatPct } from "../lib/format";
import {
  featureCenter,
  RISK_FILL_COLORS,
  RISK_LEGEND_COLORS,
  SELECTED_COUNTY_GOLD,
  SELECTED_COUNTY_LINE
} from "../lib/mapStyles";
import { MONTHS } from "../lib/months";

type CountiesGeo = GeoJSON.FeatureCollection;
type ViewMode = "snapshot" | "outlook";

export default function App() {
  const mapRef = useRef<MapRef>(null);
  const [health, setHealth] = useState<{ status: "idle" | "loading" | "ready" | "error"; value?: any; err?: string }>({ status: "idle" });
  const [viewMode, setViewMode] = useState<ViewMode>("outlook");
  const [forecast, setForecast] = useState<{ status: "idle" | "loading" | "ready" | "error"; value?: Forecast; err?: string }>({ status: "idle" });
  const [horizon, setHorizon] = useState<{ status: "idle" | "loading" | "ready" | "error"; value?: HorizonForecast; err?: string }>({ status: "idle" });
  const [outlookYear, setOutlookYear] = useState(2026);
  const [sitrep, setSitrep] = useState<{ status: "idle" | "loading" | "ready" | "error"; value?: Sitrep; err?: string }>({ status: "idle" });
  const [counties, setCounties] = useState<{ status: "idle" | "loading" | "ready" | "error"; value?: CountiesGeo; err?: string }>({ status: "idle" });
  const [catalog, setCatalog] = useState<AvailableYears | null>(null);
  const [dataset, setDataset] = useState<DatasetStatus | null>(null);

  const [year, setYear] = useState(2024);
  const [month, setMonth] = useState(6);
  const [style, setStyle] = useState<"eoc" | "insurance" | "public">("eoc");
  const [selectedGeoid, setSelectedGeoid] = useState<string | null>(null);
  const [hoverGeoid, setHoverGeoid] = useState<string | null>(null);

  useEffect(() => {
    setHealth({ status: "loading" });
    getHealth()
      .then((v) => setHealth({ status: "ready", value: v }))
      .catch((e) => setHealth({ status: "error", err: String(e?.message ?? e) }));
    getAvailableYears().then(setCatalog).catch(() => setCatalog(null));
    getDatasetStatus().then(setDataset).catch(() => setDataset(null));
  }, []);

  const yearOptions = useMemo(() => {
    if (dataset?.ingested_years?.length) return dataset.ingested_years;
    if (catalog?.years?.length) return catalog.years.map((y) => y.year);
    return Array.from({ length: 21 }, (_, i) => 2005 + i);
  }, [dataset?.ingested_years, catalog?.years]);

  const baseYear = useMemo(() => {
    if (dataset?.ingested_years?.length) return dataset.ingested_years[dataset.ingested_years.length - 1]!;
    return yearOptions[yearOptions.length - 1] ?? 2025;
  }, [dataset?.ingested_years, yearOptions]);

  useEffect(() => {
    if (viewMode !== "snapshot") return;
    setForecast({ status: "loading" });
    setSelectedGeoid(null);
    postForecast({ year, month })
      .then((v) => setForecast({ status: "ready", value: v }))
      .catch((e) => setForecast({ status: "error", err: String(e?.message ?? e) }));
  }, [year, month, viewMode]);

  useEffect(() => {
    if (viewMode !== "outlook") return;
    setHorizon({ status: "loading" });
    setSelectedGeoid(null);
    postHorizonForecast({ month, horizon_years: 10, base_year: baseYear })
      .then((v) => {
        setHorizon({ status: "ready", value: v });
        setOutlookYear(v.start_year);
      })
      .catch((e) => setHorizon({ status: "error", err: String(e?.message ?? e) }));
  }, [month, baseYear, viewMode]);

  useEffect(() => {
    setCounties({ status: "loading" });
    fetch("https://cdn.jsdelivr.net/npm/us-atlas@3/counties-10m.json")
      .then((r) => {
        if (!r.ok) throw new Error(`TopoJSON download failed (${r.status})`);
        return r.json();
      })
      .then((topology) => {
        const fc = topojsonFeature(topology, topology.objects.counties) as any;
        setCounties({ status: "ready", value: fc as CountiesGeo });
      })
      .catch((e) => setCounties({ status: "error", err: String(e?.message ?? e) }));
  }, []);

  const activeSnapshot = useMemo(() => {
    if (viewMode !== "outlook" || !horizon.value?.snapshots?.length) return null;
    return (
      horizon.value.snapshots.find((s) => s.year === outlookYear) ??
      horizon.value.snapshots[horizon.value.snapshots.length - 1]
    );
  }, [viewMode, horizon.value, outlookYear]);

  const forecastItems = useMemo(() => {
    if (viewMode === "outlook") return activeSnapshot?.items ?? [];
    return forecast.value?.items ?? [];
  }, [viewMode, activeSnapshot?.items, forecast.value?.items]);

  const activeModelLabel = viewMode === "outlook" ? horizon.value?.model : forecast.value?.model;
  const activeStatus = viewMode === "outlook" ? horizon.status : forecast.status;

  const forecastByGeoid = useMemo(
    () => new globalThis.Map(forecastItems.map((x) => [x.geoid, x])),
    [forecastItems]
  );

  const geojson = useMemo(() => {
    const base = counties.value;
    if (!base) return { type: "FeatureCollection", features: [] } as CountiesGeo;
    return {
      ...base,
      features: base.features.map((f: any) => {
        const id = String(f.id ?? f.properties?.id ?? "").padStart(5, "0");
        const item = forecastByGeoid.get(id);
        return {
          ...f,
          properties: { ...(f.properties ?? {}), geoid: id, risk: item?.risk_score ?? 0 }
        };
      })
    } as CountiesGeo;
  }, [counties.value, forecastByGeoid]);

  useEffect(() => {
    if (yearOptions.length && !yearOptions.includes(year)) {
      setYear(yearOptions[yearOptions.length - 1]!);
    }
  }, [yearOptions, year]);

  const chartData = useMemo(
    () =>
      [...forecastItems]
        .sort((a, b) => b.risk_score - a.risk_score)
        .slice(0, 15)
        .map((x) => ({
          geoid: x.geoid,
          name: `${x.county}, ${x.state}`,
          risk: Math.round(x.risk_score * 100),
          property: Math.round(x.expected_property_damage_usd),
          crop: Math.round(x.expected_crop_damage_usd)
        })),
    [forecastItems]
  );

  const outlookTimeline = useMemo(() => {
    if (!horizon.value?.snapshots?.length) return [];
    const geoid = selectedGeoid;
    return horizon.value.snapshots.map((snap) => {
      if (geoid) {
        const county = snap.items.find((x) => x.geoid === geoid);
        return {
          year: snap.year,
          risk: Math.round((county?.risk_score ?? 0) * 100),
          label: county ? `${county.county}, ${county.state}` : "Selected county"
        };
      }
      const avg = snap.items.reduce((s, x) => s + x.risk_score, 0) / Math.max(snap.items.length, 1);
      return { year: snap.year, risk: Math.round(avg * 100), label: "National avg" };
    });
  }, [horizon.value, selectedGeoid]);

  const outlookYearRange = useMemo(() => {
    if (!horizon.value) return { min: baseYear + 1, max: baseYear + 10 };
    return { min: horizon.value.start_year, max: horizon.value.end_year };
  }, [horizon.value, baseYear]);

  const selectedCounty = selectedGeoid ? forecastByGeoid.get(selectedGeoid) : undefined;

  const focusCountyOnMap = useCallback(
    (geoid: string) => {
      const feature = geojson.features.find((f) => String((f as any).properties?.geoid) === geoid);
      if (!feature) return;
      const center = featureCenter(feature);
      if (center) {
        mapRef.current?.flyTo({ center, zoom: 6.5, duration: 900 });
      }
    },
    [geojson]
  );

  const selectCounty = useCallback(
    (geoid: string) => {
      setSelectedGeoid(geoid);
      focusCountyOnMap(geoid);
    },
    [focusCountyOnMap]
  );

  const onMapClick = useCallback(
    (e: MapLayerMouseEvent) => {
      const feature = e.features?.[0];
      const geoid = feature?.properties?.geoid;
      if (geoid) selectCounty(String(geoid));
    },
    [selectCounty]
  );

  const onMapHover = useCallback((e: MapLayerMouseEvent) => {
    const geoid = e.features?.[0]?.properties?.geoid;
    setHoverGeoid(geoid ? String(geoid) : null);
  }, []);

  async function runSitrep() {
    setSitrep({ status: "loading" });
    try {
      const v = await postSitrep({
        style,
        year,
        month,
        mode: viewMode,
        geoid: selectedGeoid,
        base_year: baseYear,
        target_year: viewMode === "outlook" ? outlookYear : undefined
      });
      setSitrep({ status: "ready", value: v });
    } catch (e: any) {
      setSitrep({ status: "error", err: String(e?.message ?? e) });
    }
  }

  return (
    <div className="h-screen w-screen grid grid-cols-[420px_1fr] bg-stone-200 text-stone-900 font-sans">
      <aside className="border-r border-stormsage-panel-border bg-stormsage-panel p-5 overflow-auto shadow-sm">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-sky-700 via-sky-600 to-amber-500 grid place-items-center shadow-md">
            <CloudLightning className="h-6 w-6 text-white" />
          </div>
          <div>
            <div className="text-lg font-bold tracking-tight text-stone-900">StormSage</div>
            <div className="text-xs font-medium text-stone-600">Impact forecasting + grounded sitreps</div>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-3">
          <div className="rounded-xl border border-stone-300 bg-white p-3 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-stone-600">
              <Gauge className="h-4 w-4 text-sky-700" />
              Compute
            </div>
            <div className="mt-1 text-sm font-semibold text-stone-900">
              {health.status === "ready" ? (
                <span className="inline-flex flex-wrap items-center gap-2">
                  <span className="px-2 py-0.5 rounded-md bg-sky-100 text-sky-900 border border-sky-200">
                    {health.value.device.toUpperCase()}
                  </span>
                  <span className="text-stone-700">CUDA: {String(health.value.cuda_available)}</span>
                </span>
              ) : health.status === "loading" ? (
                <span className="inline-flex items-center gap-2 text-stone-600">
                  <Loader2 className="h-4 w-4 animate-spin text-sky-700" />
                  Checking…
                </span>
              ) : (
                <span className="inline-flex items-center gap-2 text-red-700">
                  <ShieldAlert className="h-4 w-4" />
                  API not reachable
                </span>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-stone-300 bg-white p-3 shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-stone-600">
              <Layers3 className="h-4 w-4 text-sky-700" />
              Model
            </div>
            <div className="mt-1 text-sm font-semibold text-stone-900">
              {activeStatus === "ready" ? (
                <span className="inline-flex flex-wrap items-center gap-2">
                  <span className="px-2 py-0.5 rounded-md bg-amber-100 text-amber-950 border border-amber-200">
                    {activeModelLabel}
                  </span>
                  <span className="text-stone-700">{forecastItems.length} counties</span>
                </span>
              ) : (
                <span className="text-stone-600">loading…</span>
              )}
            </div>
          </div>
        </div>

        <div className="mt-5 rounded-xl border border-stone-300 bg-white p-4 shadow-sm">
          <div className="text-sm font-bold text-stone-900">Forecast controls</div>

          <div className="mt-3 grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setViewMode("snapshot")}
              className={`rounded-lg border px-3 py-2 text-xs font-bold transition ${
                viewMode === "snapshot"
                  ? "border-sky-600 bg-sky-50 text-sky-900"
                  : "border-stone-300 bg-stone-50 text-stone-700 hover:border-stone-400"
              }`}
            >
              Historical snapshot
            </button>
            <button
              type="button"
              onClick={() => setViewMode("outlook")}
              className={`rounded-lg border px-3 py-2 text-xs font-bold transition ${
                viewMode === "outlook"
                  ? "border-amber-600 bg-amber-50 text-amber-950"
                  : "border-stone-300 bg-stone-50 text-stone-700 hover:border-stone-400"
              }`}
            >
              10-year outlook
            </button>
          </div>

          <div className="mt-3 grid grid-cols-2 gap-3">
            {viewMode === "snapshot" ? (
              <label className="text-xs font-semibold text-stone-700">
                Year
                <select
                  value={year}
                  onChange={(e) => setYear(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg bg-stone-50 border border-stone-300 px-3 py-2 text-sm font-medium text-stone-900 outline-none focus:border-sky-600 focus:ring-2 focus:ring-sky-200"
                >
                  {yearOptions.map((y) => (
                    <option key={y} value={y}>
                      {y}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label className="text-xs font-semibold text-stone-700 col-span-1">
                Outlook year
                <div className="mt-1 flex items-center gap-2">
                  <input
                    type="range"
                    min={outlookYearRange.min}
                    max={outlookYearRange.max}
                    value={Math.min(Math.max(outlookYear, outlookYearRange.min), outlookYearRange.max)}
                    onChange={(e) => setOutlookYear(Number(e.target.value))}
                    className="w-full accent-amber-600"
                  />
                  <span className="min-w-[3rem] text-sm font-bold text-amber-900">{outlookYear}</span>
                </div>
              </label>
            )}
            <label className="text-xs font-semibold text-stone-700">
              Month
              <select
                value={month}
                onChange={(e) => setMonth(Number(e.target.value))}
                className="mt-1 w-full rounded-lg bg-stone-50 border border-stone-300 px-3 py-2 text-sm font-medium text-stone-900 outline-none focus:border-sky-600 focus:ring-2 focus:ring-sky-200"
              >
                {MONTHS.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {viewMode === "outlook" && horizon.status === "ready" ? (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950">
              <span className="inline-flex items-center gap-1.5 font-bold">
                <CalendarRange className="h-3.5 w-3.5" />
                {MONTHS.find((m) => m.value === month)?.label} risk · {horizon.value?.start_year}–{horizon.value?.end_year}
              </span>
              <div className="mt-1 text-amber-900/90">
                Trained on {baseYear} history; slide the year to see how county risk evolves month-by-month across the decade.
              </div>
            </div>
          ) : null}

          <div className="mt-3 space-y-1 text-xs font-medium leading-relaxed text-stone-700">
            <div className="inline-flex items-center gap-2">
              <Cpu className="h-4 w-4 text-sky-700" />
              NOAA bulk data: {catalog ? `${catalog.min_year}–${catalog.max_year} (${catalog.count} years)` : "loading catalog…"}
            </div>
            {dataset && dataset.ingested_years.length > 0 ? (
              <div className="text-stone-800">
                Ingested locally: {dataset.ingested_years[0]}–{dataset.ingested_years[dataset.ingested_years.length - 1]} (
                {dataset.ingested_years.length} years, {dataset.feature_rows.toLocaleString()} rows)
              </div>
            ) : (
              <div>No years ingested yet — run POST /ingest for the years you want.</div>
            )}
          </div>
        </div>

        <div className="mt-5 rounded-xl border border-stone-300 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div className="text-sm font-bold text-stone-900">Grounded SitRep</div>
            <select
              value={style}
              onChange={(e) => setStyle(e.target.value as any)}
              className="rounded-lg bg-stone-50 border border-stone-300 px-2 py-1 text-xs font-semibold text-stone-900 outline-none focus:border-sky-600 focus:ring-2 focus:ring-sky-200"
            >
              <option value="eoc">EOC (Emergency Ops)</option>
              <option value="insurance">Insurance</option>
              <option value="public">Public</option>
            </select>
          </div>
          <div className="mt-1 text-xs font-medium text-stone-600">
            Report for {MONTHS.find((m) => m.value === month)?.label}{" "}
            {viewMode === "outlook" ? `${outlookYear} (projected)` : year}
            {selectedGeoid && selectedCounty ? ` · focus: ${selectedCounty.county}, ${selectedCounty.state}` : ""}
          </div>

          <button
            onClick={runSitrep}
            className="mt-3 w-full rounded-lg bg-sky-700 hover:bg-sky-800 text-white transition px-3 py-2 text-sm font-bold shadow-sm"
          >
            Generate SitRep
          </button>

          {sitrep.status === "loading" && (
            <div className="mt-3 text-xs font-medium text-stone-700 inline-flex items-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-sky-700" />
              Generating…
            </div>
          )}
          {sitrep.status === "error" && <div className="mt-3 text-xs font-semibold text-red-700">{sitrep.err}</div>}
          {sitrep.status === "ready" && (
            <div className="mt-3 space-y-3">
              <div className="text-sm font-medium leading-relaxed text-stone-800">{sitrep.value?.summary}</div>
              {(sitrep.value?.sections ?? []).map((s) => (
                <div key={s.title} className="rounded-lg border border-stone-200 bg-stone-50 p-3">
                  <div className="text-xs font-bold text-stone-900">{s.title}</div>
                  <ul className="mt-2 space-y-1 text-sm text-stone-800 list-disc pl-4">
                    {s.bullets.map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                  <div className="mt-2 text-xs font-medium text-stone-600">
                    Evidence: {s.citations.slice(0, 3).join(" · ")}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </aside>

      <main className="grid grid-rows-[1fr_280px] min-h-0 overflow-hidden">
        <div className="relative min-h-0 h-full w-full">
          <MapGL
            ref={mapRef}
            style={{ width: "100%", height: "100%" }}
            initialViewState={{ longitude: -96, latitude: 37.8, zoom: 3.4 }}
            mapStyle="https://demotiles.maplibre.org/style.json"
            attributionControl={false}
            interactiveLayerIds={["county-fill"]}
            cursor={hoverGeoid || selectedGeoid ? "pointer" : "grab"}
            onClick={onMapClick}
            onMouseMove={onMapHover}
            onMouseLeave={() => setHoverGeoid(null)}
          >
            <Source id="counties" type="geojson" data={geojson as any}>
              <Layer
                id="county-fill"
                type="fill"
                paint={{
                  "fill-color": RISK_FILL_COLORS as any,
                  "fill-opacity": 0.78
                }}
              />
              <Layer
                id="county-outline"
                type="line"
                paint={{
                  "line-color": "rgba(68,64,60,0.35)",
                  "line-width": 0.4
                }}
              />
              {hoverGeoid && hoverGeoid !== selectedGeoid ? (
                <Layer
                  id="county-hover"
                  type="line"
                  filter={["==", ["get", "geoid"], hoverGeoid]}
                  paint={{
                    "line-color": "#0369a1",
                    "line-width": 2
                  }}
                />
              ) : null}
              {selectedGeoid ? (
                <Layer
                  id="county-selected-outline"
                  type="line"
                  filter={["==", ["get", "geoid"], selectedGeoid]}
                  paint={SELECTED_COUNTY_LINE as any}
                />
              ) : null}
            </Source>
          </MapGL>
          <div className="absolute left-4 top-4 rounded-xl border border-stone-300 bg-white/95 backdrop-blur px-4 py-3 shadow-lg max-w-xs">
            <div className="text-sm font-bold text-stone-900">
              {viewMode === "outlook" ? "10-year county risk outlook" : "County impact heat"}
            </div>
            <div className="text-xs font-medium text-stone-700">
              {viewMode === "outlook" ? (
                <>
                  {MONTHS.find((m) => m.value === month)?.label} {outlookYear} — slide the year in the sidebar to animate the map.
                </>
              ) : counties.status === "ready" ? (
                "Click a county to highlight it with a gold outline."
              ) : counties.status === "loading" ? (
                "Loading county geometry…"
              ) : (
                counties.err
              )}
            </div>
            <div className="mt-2 flex items-center gap-1 text-[10px] font-semibold text-stone-600">
              <span className="h-2 w-6 rounded-sm" style={{ background: RISK_LEGEND_COLORS.safe }} />
              safe
              <span className="h-2 w-6 rounded-sm" style={{ background: RISK_LEGEND_COLORS.moderate }} />
              risky
              <span className="h-2 w-6 rounded-sm" style={{ background: RISK_LEGEND_COLORS.high }} />
              extreme
            </div>
          </div>
          {selectedCounty ? (
            <div
              className="absolute right-4 top-4 rounded-xl border-2 bg-white px-4 py-3 shadow-lg"
              style={{ borderColor: SELECTED_COUNTY_GOLD }}
            >
              <div className="text-[10px] font-bold uppercase tracking-wide" style={{ color: "#a16207" }}>
                Selected county
              </div>
              <div className="text-sm font-bold text-stone-900">
                {selectedCounty.county}, {selectedCounty.state}
              </div>
              <div className="mt-1 text-xs font-semibold text-stone-700">
                Risk {formatPct(selectedCounty.risk_score)} · Damage {formatMoney(selectedCounty.expected_property_damage_usd)}
              </div>
              {selectedCounty.property_value_usd ? (
                <div className="mt-1 space-y-0.5 text-xs font-semibold text-stone-700">
                  <div>
                    Home value {formatMoney(selectedCounty.property_value_usd)}
                    <span className="ml-1 text-stone-500">
                      ({viewMode === "outlook" ? "projected" : "actual"})
                    </span>
                  </div>
                  <div className="text-amber-800">
                    Value at risk {formatMoney(selectedCounty.value_at_risk_usd ?? 0)}
                  </div>
                </div>
              ) : null}
              <button
                type="button"
                onClick={() => setSelectedGeoid(null)}
                className="mt-2 text-xs font-semibold text-amber-800 hover:text-amber-950"
              >
                Clear selection
              </button>
            </div>
          ) : null}
        </div>

        <div className="border-t border-stone-300 bg-white p-4 shadow-[0_-4px_24px_rgba(0,0,0,0.08)]">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm font-bold text-stone-900 inline-flex items-center gap-2">
                {viewMode === "outlook" ? (
                  <>
                    <TrendingUp className="h-4 w-4 text-amber-700" />
                    10-year risk trajectory
                  </>
                ) : (
                  "Forecast snapshot"
                )}
              </div>
              <div className="text-xs font-medium text-stone-600">
                {viewMode === "outlook"
                  ? selectedGeoid
                    ? "Selected county risk by year — click the map to pick a county"
                    : "National average risk by year — select a county on the map for its trajectory"
                  : "Top 15 counties by risk — click a bar to highlight on the map"}
              </div>
            </div>
            {activeStatus === "error" && (
              <div className="text-xs font-semibold text-red-700">
                {viewMode === "outlook" ? horizon.err : forecast.err}
              </div>
            )}
          </div>

          <div className="mt-3 h-[220px]">
            {viewMode === "outlook" ? (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={outlookTimeline} margin={{ left: 4, right: 16, top: 8, bottom: 8 }}>
                  <CartesianGrid stroke="rgba(120,113,108,0.25)" vertical={false} />
                  <XAxis dataKey="year" tick={{ fill: "#44403c", fontSize: 11, fontWeight: 600 }} />
                  <YAxis tick={{ fill: "#44403c", fontSize: 11, fontWeight: 600 }} domain={[0, 100]} />
                  <Tooltip
                    contentStyle={{
                      background: "#ffffff",
                      border: "1px solid #d6d3d1",
                      borderRadius: 12,
                      color: "#1c1917",
                      fontWeight: 600
                    }}
                    formatter={(value: any) => [`${value}%`, "risk"]}
                    labelFormatter={(y) => `${MONTHS.find((m) => m.value === month)?.label} ${y}`}
                  />
                  <Line
                    type="monotone"
                    dataKey="risk"
                    stroke="#d97706"
                    strokeWidth={3}
                    dot={{ r: 4, fill: "#b45309", stroke: "#fff", strokeWidth: 2 }}
                    activeDot={{ r: 6, fill: "#dc2626" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={chartData}
                  margin={{ left: 4, right: 8, top: 8, bottom: 48 }}
                  onClick={(state: any) => {
                    const geoid = state?.activePayload?.[0]?.payload?.geoid;
                    if (geoid) selectCounty(String(geoid));
                  }}
                >
                  <CartesianGrid stroke="rgba(120,113,108,0.25)" vertical={false} />
                  <XAxis
                    dataKey="name"
                    interval={0}
                    angle={-32}
                    textAnchor="end"
                    height={56}
                    tick={{ fill: "#44403c", fontSize: 10, fontWeight: 600 }}
                  />
                  <YAxis tick={{ fill: "#44403c", fontSize: 11, fontWeight: 600 }} domain={[0, 100]} />
                  <Tooltip
                    cursor={{ fill: "rgba(14,165,233,0.12)" }}
                    contentStyle={{
                      background: "#ffffff",
                      border: "1px solid #d6d3d1",
                      borderRadius: 12,
                      color: "#1c1917",
                      fontWeight: 600
                    }}
                    labelStyle={{ color: "#292524", fontWeight: 700 }}
                    itemStyle={{ color: "#44403c" }}
                    formatter={(value: any, name: any) => {
                      if (name === "risk") return [`${value}%`, "risk"];
                      if (name === "property") return [formatMoney(value), "property dmg"];
                      if (name === "crop") return [formatMoney(value), "crop dmg"];
                      return [value, name];
                    }}
                  />
                  <Bar dataKey="risk" radius={[4, 4, 0, 0]}>
                    {chartData.map((entry) => (
                      <Cell
                        key={entry.geoid}
                      fill={entry.geoid === selectedGeoid ? SELECTED_COUNTY_GOLD : "#94a3b8"}
                      stroke={entry.geoid === selectedGeoid ? "#a16207" : "transparent"}
                        strokeWidth={entry.geoid === selectedGeoid ? 2 : 0}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
          <div className="mt-2 text-xs font-medium text-stone-600">
            {viewMode === "outlook"
              ? `Horizon model projects ${MONTHS.find((m) => m.value === month)?.label} county risk from ${outlookYearRange.min} through ${outlookYearRange.max}.`
              : "Map: dark blue (safe) → orange (risky) → red (extreme); gold outline for selected county."}
          </div>
        </div>
      </main>
    </div>
  );
}

