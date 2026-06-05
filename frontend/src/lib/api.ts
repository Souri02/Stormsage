import { z } from "zod";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

export const HealthSchema = z.object({
  ok: z.boolean(),
  service: z.string(),
  device: z.enum(["cpu", "cuda"]),
  cuda_available: z.boolean()
});

export type Health = z.infer<typeof HealthSchema>;

export const ForecastItemSchema = z.object({
  geoid: z.string(),
  state: z.string(),
  county: z.string(),
  risk_score: z.number(),
  expected_property_damage_usd: z.number(),
  expected_crop_damage_usd: z.number(),
  expected_injuries: z.number(),
  expected_fatalities: z.number(),
  property_value_usd: z.number().nullable().optional(),
  value_at_risk_usd: z.number().nullable().optional(),
  damage_pct_of_home_value: z.number().nullable().optional()
});

export const ForecastSchema = z.object({
  year: z.number(),
  month: z.number(),
  model: z.string(),
  items: z.array(ForecastItemSchema)
});

export type Forecast = z.infer<typeof ForecastSchema>;
export type ForecastItem = z.infer<typeof ForecastItemSchema>;

export const STATIC_MODE =
  import.meta.env.VITE_STATIC === "1" || import.meta.env.VITE_STATIC === "true";

export const SitrepSchema = z.object({
  summary: z.string(),
  citations: z.array(z.string()),
  sections: z.array(
    z.object({
      title: z.string(),
      bullets: z.array(z.string()),
      citations: z.array(z.string())
    })
  )
});

export type Sitrep = z.infer<typeof SitrepSchema>;

export const AvailableYearsSchema = z.object({
  source: z.string(),
  count: z.number(),
  min_year: z.number(),
  max_year: z.number(),
  years: z.array(z.object({ year: z.number(), created: z.string() }))
});

export type AvailableYears = z.infer<typeof AvailableYearsSchema>;

export const DatasetStatusSchema = z.object({
  features_table: z.string(),
  ingested_years: z.array(z.number()),
  feature_rows: z.number(),
  train_rows: z.number(),
  model_trained: z.boolean(),
  horizon_model_trained: z.boolean().optional()
});

export const HorizonForecastSchema = z.object({
  month: z.number(),
  horizon_years: z.number(),
  base_year: z.number(),
  start_year: z.number(),
  end_year: z.number(),
  model: z.string(),
  snapshots: z.array(
    z.object({
      year: z.number(),
      month: z.number(),
      items: z.array(ForecastItemSchema)
    })
  )
});

export type HorizonForecast = z.infer<typeof HorizonForecastSchema>;

export type DatasetStatus = z.infer<typeof DatasetStatusSchema>;

async function parseApiError(res: Response, path: string): Promise<never> {
  let detail = "";
  try {
    const body = await res.json();
    detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? body);
  } catch {
    detail = await res.text().catch(() => "");
  }
  if (res.status === 404 && path.includes("/forecast/horizon")) {
    throw new Error(
      "Horizon API not found (404). Restart the backend: cd backend; .\\scripts\\serve.ps1 — then refresh this page."
    );
  }
  throw new Error(detail ? `API error ${res.status}: ${detail}` : `API error ${res.status} on ${path}`);
}

async function apiGet(path: string) {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) await parseApiError(res, path);
  return res.json();
}

async function apiPost(path: string, body: unknown) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  if (!res.ok) await parseApiError(res, path);
  return res.json();
}

export async function getHealth(): Promise<Health> {
  if (STATIC_MODE) return (await import("./staticData")).staticHealth();
  const json = await apiGet("/health");
  return HealthSchema.parse(json);
}

export async function postForecast(input: {
  year: number;
  month: number;
  state?: string;
}): Promise<Forecast> {
  if (STATIC_MODE) return (await import("./staticData")).staticForecast(input.year, input.month);
  const json = await apiPost("/forecast", input);
  return ForecastSchema.parse(json);
}

export async function postHorizonForecast(input: {
  month: number;
  horizon_years?: number;
  base_year?: number;
  state?: string;
}): Promise<HorizonForecast> {
  if (STATIC_MODE) return (await import("./staticData")).staticHorizon(input.month);
  const json = await apiPost("/forecast/horizon", input);
  return HorizonForecastSchema.parse(json);
}

export async function postSitrep(input: {
  style: "eoc" | "insurance" | "public";
  year: number;
  month: number;
  mode: "snapshot" | "outlook";
  geoid?: string | null;
  state?: string;
  base_year?: number;
  target_year?: number;
}): Promise<Sitrep> {
  if (STATIC_MODE) return (await import("./staticData")).staticSitrep(input);
  const json = await apiPost("/sitrep", input);
  return SitrepSchema.parse(json);
}

export async function getAvailableYears(): Promise<AvailableYears> {
  if (STATIC_MODE) return (await import("./staticData")).staticAvailableYears();
  const json = await apiGet("/years/available");
  return AvailableYearsSchema.parse(json);
}

export async function getDatasetStatus(): Promise<DatasetStatus> {
  if (STATIC_MODE) return (await import("./staticData")).staticDatasetStatus();
  const json = await apiGet("/years/ingested");
  return DatasetStatusSchema.parse(json);
}

