// Static-mode data layer: reads precomputed JSON (GitHub Pages) instead of the API.
import type {
  AvailableYears,
  DatasetStatus,
  Forecast,
  ForecastItem,
  Health,
  HorizonForecast,
  Sitrep
} from "./api";
import { buildSitrep, type SitrepMode, type SitrepStyle } from "./sitrep";

const DATA_BASE = `${import.meta.env.BASE_URL}data`;

type Block = {
  g: string[];
  r: number[];
  pd: number[];
  cd: number[];
  inj: number[];
  ft: number[];
  pv: (number | null)[];
  vr: (number | null)[];
};

type Meta = {
  service: string;
  years: number[];
  months: number[];
  base_year: number;
  start_year: number;
  end_year: number;
  horizon_years: number;
  feature_rows: number;
  counties: number;
  baseline_model: string;
  horizon_model: string;
  property_enabled: boolean;
  source: { min_year: number; max_year: number; count: number };
};

type Counties = Record<string, [string, string]>;

let metaCache: Promise<Meta> | null = null;
let countiesCache: Promise<Counties> | null = null;
const snapshotCache = new Map<number, Promise<Record<string, Block>>>();
const horizonCache = new Map<number, Promise<Record<string, Block>>>();

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(`${DATA_BASE}/${path}`);
  if (!res.ok) throw new Error(`Static data missing: ${path} (${res.status})`);
  return res.json() as Promise<T>;
}

function getMeta(): Promise<Meta> {
  if (!metaCache) metaCache = fetchJson<Meta>("meta.json");
  return metaCache;
}

function getCounties(): Promise<Counties> {
  if (!countiesCache) countiesCache = fetchJson<Counties>("counties.json");
  return countiesCache;
}

function decodeBlock(block: Block, counties: Counties): ForecastItem[] {
  const out: ForecastItem[] = [];
  for (let i = 0; i < block.g.length; i++) {
    const geoid = block.g[i]!;
    const meta = counties[geoid] ?? ["", ""];
    const pv = block.pv[i];
    const pd = block.pd[i]!;
    out.push({
      geoid,
      county: meta[0],
      state: meta[1],
      risk_score: block.r[i]! / 1000,
      expected_property_damage_usd: pd,
      expected_crop_damage_usd: block.cd[i]!,
      expected_injuries: block.inj[i]! / 100,
      expected_fatalities: block.ft[i]! / 100,
      property_value_usd: pv ?? null,
      value_at_risk_usd: block.vr[i] ?? null,
      damage_pct_of_home_value: pv ? (pd / pv) * 100 : null
    });
  }
  return out;
}

function loadSnapshotFile(year: number): Promise<Record<string, Block>> {
  let p = snapshotCache.get(year);
  if (!p) {
    p = fetchJson<{ months: Record<string, Block> }>(`snapshot/${year}.json`).then((d) => d.months);
    snapshotCache.set(year, p);
  }
  return p;
}

function loadHorizonFile(month: number): Promise<Record<string, Block>> {
  let p = horizonCache.get(month);
  if (!p) {
    p = fetchJson<{ years: Record<string, Block> }>(`horizon/${month}.json`).then((d) => d.years);
    horizonCache.set(month, p);
  }
  return p;
}

export async function staticHealth(): Promise<Health> {
  const meta = await getMeta();
  return { ok: true, service: `${meta.service} (static)`, device: "cpu", cuda_available: false };
}

export async function staticAvailableYears(): Promise<AvailableYears> {
  const meta = await getMeta();
  return {
    source: "NOAA NCEI Storm Events (static export)",
    count: meta.source.count,
    min_year: meta.source.min_year,
    max_year: meta.source.max_year,
    years: meta.years.map((y) => ({ year: y, created: "static" }))
  };
}

export async function staticDatasetStatus(): Promise<DatasetStatus> {
  const meta = await getMeta();
  return {
    features_table: "county_monthly",
    ingested_years: meta.years,
    feature_rows: meta.feature_rows,
    train_rows: meta.feature_rows,
    model_trained: true,
    horizon_model_trained: true
  };
}

export async function staticForecast(year: number, month: number): Promise<Forecast> {
  const [meta, counties, months] = await Promise.all([getMeta(), getCounties(), loadSnapshotFile(year)]);
  const block = months[String(month)];
  const items = block ? decodeBlock(block, counties) : [];
  return { year, month, model: meta.baseline_model, items };
}

export async function staticHorizon(month: number): Promise<HorizonForecast> {
  const [meta, counties, years] = await Promise.all([getMeta(), getCounties(), loadHorizonFile(month)]);
  const yearKeys = Object.keys(years)
    .map(Number)
    .sort((a, b) => a - b);
  const snapshots = yearKeys.map((y) => ({
    year: y,
    month,
    items: decodeBlock(years[String(y)]!, counties)
  }));
  return {
    month,
    horizon_years: meta.horizon_years,
    base_year: meta.base_year,
    start_year: yearKeys[0] ?? meta.start_year,
    end_year: yearKeys[yearKeys.length - 1] ?? meta.end_year,
    model: meta.horizon_model,
    snapshots
  };
}

export async function staticSitrep(input: {
  style: SitrepStyle;
  year: number;
  month: number;
  mode: SitrepMode;
  geoid?: string | null;
  target_year?: number;
}): Promise<Sitrep> {
  const meta = await getMeta();
  let items: ForecastItem[];
  let periodLabel: string;
  let modelName: string;
  const monthName = MONTH_NAMES[input.month - 1];

  if (input.mode === "outlook") {
    const hz = await staticHorizon(input.month);
    const target = input.target_year ?? hz.start_year;
    const snap = hz.snapshots.find((s) => s.year === target) ?? hz.snapshots[0];
    items = snap?.items ?? [];
    periodLabel = `${monthName} ${snap?.year ?? target} (projected)`;
    modelName = hz.model;
  } else {
    const fc = await staticForecast(input.year, input.month);
    items = fc.items;
    periodLabel = `${monthName} ${input.year}`;
    modelName = fc.model;
  }

  return buildSitrep(items, {
    style: input.style,
    periodLabel,
    mode: input.mode,
    selectedGeoid: input.geoid ?? null,
    modelName
  });
}

const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"
];
