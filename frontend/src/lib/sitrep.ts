// Client-side SitRep generation (mirrors backend app/services/sitrep.py) for static mode.
import type { ForecastItem, Sitrep } from "./api";

export type SitrepStyle = "eoc" | "insurance" | "public";
export type SitrepMode = "snapshot" | "outlook";

function money(v: number | null | undefined): string {
  const n = Number(v ?? 0);
  if (n >= 1_000_000_000) return `$${(n / 1_000_000_000).toFixed(1)}B`;
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `$${Math.round(n / 1_000)}K`;
  return `$${Math.round(n)}`;
}

function band(score: number): string {
  if (score >= 0.8) return "Extreme";
  if (score >= 0.6) return "High";
  if (score >= 0.4) return "Moderate";
  if (score >= 0.2) return "Elevated";
  return "Safe";
}

export function buildSitrep(
  items: ForecastItem[],
  opts: {
    style: SitrepStyle;
    periodLabel: string;
    mode: SitrepMode;
    selectedGeoid: string | null;
    modelName: string;
  }
): Sitrep {
  const { style, periodLabel, mode, selectedGeoid, modelName } = opts;

  if (!items.length) {
    return {
      summary: "No counties matched the current selection, so no report could be generated.",
      sections: [],
      citations: []
    };
  }

  const ranked = [...items].sort((a, b) => b.risk_score - a.risk_score);
  const n = ranked.length;
  const nExtreme = ranked.filter((x) => x.risk_score >= 0.8).length;
  const nHigh = ranked.filter((x) => x.risk_score >= 0.6 && x.risk_score < 0.8).length;
  const totalProp = ranked.reduce((s, x) => s + (x.expected_property_damage_usd || 0), 0);
  const totalInj = ranked.reduce((s, x) => s + (x.expected_injuries || 0), 0);
  const totalFat = ranked.reduce((s, x) => s + (x.expected_fatalities || 0), 0);
  const totalVar = ranked.reduce((s, x) => s + (x.value_at_risk_usd || 0), 0);

  const top = ranked.slice(0, 5);
  const topStr = top.map((c) => `${c.county}, ${c.state} (${Math.round(c.risk_score * 100)}%)`).join(", ");
  const horizonNote = mode === "outlook" ? "projected" : "modeled";

  const citations = [
    `model:${modelName}`,
    `features:county_monthly (period ${periodLabel})`,
    ...top.slice(0, 3).map((c) => `county:${c.county},${c.state} FIPS=${c.geoid}`)
  ];

  const scope = `${periodLabel} · ${n.toLocaleString()} counties`;

  const sections: Sitrep["sections"] = [];

  const selected = selectedGeoid ? ranked.find((x) => x.geoid === selectedGeoid) : undefined;
  if (selected) {
    const rank = ranked.indexOf(selected) + 1;
    const bullets = [
      `Risk score ${Math.round(selected.risk_score * 100)}% (${band(selected.risk_score)}), ranked #${rank} of ${n.toLocaleString()} counties for ${periodLabel}.`,
      `Expected property damage ${money(selected.expected_property_damage_usd)}; injuries ${selected.expected_injuries.toFixed(1)}, fatalities ${selected.expected_fatalities.toFixed(2)}.`
    ];
    if (selected.property_value_usd) {
      bullets.push(
        `Typical home value ${money(selected.property_value_usd)} (${horizonNote}); value at risk ${money(selected.value_at_risk_usd)}.`
      );
    }
    sections.push({ title: `Focus: ${selected.county}, ${selected.state}`, bullets, citations: citations.slice(0, 3) });
  }

  let summary: string;
  if (style === "insurance") {
    summary = `Loss-oriented outlook for ${scope}. Aggregate expected property damage ${money(totalProp)}; ${nExtreme} counties in Extreme and ${nHigh} in High risk.`;
    sections.push(
      {
        title: "Loss posture",
        bullets: [
          `Modeled property exposure: ${money(totalProp)} across ${n.toLocaleString()} counties (${horizonNote}).`,
          `Total value at risk (risk-weighted home value): ${money(totalVar)}.`,
          `Casualty exposure: ${totalInj.toFixed(0)} injuries, ${totalFat.toFixed(1)} fatalities expected.`
        ],
        citations
      },
      {
        title: "Claims triage priorities",
        bullets: [`Top concentration: ${topStr}.`, `Pre-stage adjusters for the ${nExtreme + nHigh} Extreme/High counties.`],
        citations
      }
    );
  } else if (style === "public") {
    summary = `Public safety outlook for ${scope}. ${nExtreme + nHigh} counties show elevated severe-weather risk.`;
    sections.push({
      title: "What to expect",
      bullets: [
        `Highest-risk areas: ${topStr}.`,
        `Across the region, ${nExtreme} counties are at Extreme and ${nHigh} at High risk.`,
        "Review local alerts and preparedness guidance for the listed counties."
      ],
      citations
    });
  } else {
    summary = `EOC operational picture for ${scope}. ${nExtreme} Extreme / ${nHigh} High-risk counties; expected property impact ${money(totalProp)}.`;
    sections.push(
      {
        title: "Operational summary",
        bullets: [
          `Priority counties: ${topStr}.`,
          `Stage resources for ${nExtreme + nHigh} Extreme/High counties; expected casualties ${totalInj.toFixed(0)} injuries / ${totalFat.toFixed(1)} fatalities.`
        ],
        citations
      },
      {
        title: "Information gaps",
        bullets: [
          `Figures are ${horizonNote} from ${modelName}; confirm against live warnings before tasking.`,
          "Validate top-county estimates with on-the-ground reports as they arrive."
        ],
        citations
      }
    );
  }

  return { summary, sections, citations };
}
