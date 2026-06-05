/** MapLibre fill ramp for county risk (0 = safe → 1 = extreme). */
export const RISK_FILL_COLORS = [
  "interpolate",
  ["linear"],
  ["get", "risk"],
  0,
  "#1e3a8a",
  0.2,
  "#1e40af",
  0.4,
  "#ca8a04",
  0.6,
  "#ea580c",
  0.8,
  "#ef4444",
  1,
  "#b91c1c"
] as const;

/** Legend swatches matching RISK_FILL_COLORS stops (safe → extreme). */
export const RISK_LEGEND_COLORS = {
  safe: "#1e3a8a",
  moderate: "#ca8a04",
  high: "#b91c1c"
} as const;

export const SELECTED_COUNTY_GOLD = "#d4af37";

export const SELECTED_COUNTY_LINE = {
  "line-color": SELECTED_COUNTY_GOLD,
  "line-width": 4
};

export function featureCenter(feature: GeoJSON.Feature): [number, number] | null {
  const geom = feature.geometry;
  if (!geom) return null;
  let ring: number[][] | undefined;
  if (geom.type === "Polygon") ring = geom.coordinates[0] as number[][];
  if (geom.type === "MultiPolygon") ring = geom.coordinates[0]?.[0] as number[][];
  if (!ring?.length) return null;
  let lng = 0;
  let lat = 0;
  for (const [x, y] of ring) {
    lng += x;
    lat += y;
  }
  return [lng / ring.length, lat / ring.length];
}
