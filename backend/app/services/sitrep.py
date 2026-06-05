from __future__ import annotations

from app.schemas import SitrepResponse, SitrepSection

_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _money(v: float) -> str:
    v = float(v or 0)
    if v >= 1_000_000_000:
        return f"${v / 1_000_000_000:.1f}B"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:.0f}"


def _band(score: float) -> str:
    if score >= 0.8:
        return "Extreme"
    if score >= 0.6:
        return "High"
    if score >= 0.4:
        return "Moderate"
    if score >= 0.2:
        return "Elevated"
    return "Safe"


def generate_sitrep(
    items: list[dict],
    *,
    style: str,
    period_label: str,
    mode: str,
    selected_geoid: str | None,
    model_name: str,
) -> SitrepResponse:
    """Build a situation report from real model outputs for the active period."""
    if not items:
        return SitrepResponse(
            summary="No counties matched the current selection, so no report could be generated.",
            sections=[],
            citations=[],
        )

    ranked = sorted(items, key=lambda x: float(x.get("risk_score", 0)), reverse=True)
    n = len(ranked)
    n_extreme = sum(1 for x in ranked if float(x.get("risk_score", 0)) >= 0.8)
    n_high = sum(1 for x in ranked if 0.6 <= float(x.get("risk_score", 0)) < 0.8)
    total_prop = sum(float(x.get("expected_property_damage_usd", 0)) for x in ranked)
    total_inj = sum(float(x.get("expected_injuries", 0)) for x in ranked)
    total_fat = sum(float(x.get("expected_fatalities", 0)) for x in ranked)
    total_var = sum(float(x.get("value_at_risk_usd") or 0) for x in ranked)

    top = ranked[:5]
    top_str = ", ".join(f"{c['county']}, {c['state']} ({int(round(float(c['risk_score']) * 100))}%)" for c in top)

    selected = next((x for x in ranked if str(x.get("geoid")) == str(selected_geoid)), None) if selected_geoid else None

    citations = [
        f"model:{model_name}",
        f"features:county_monthly (period {period_label})",
    ] + [f"county:{c['county']},{c['state']} FIPS={c['geoid']}" for c in top[:3]]

    scope = f"{period_label} · {n:,} counties"
    horizon_note = "projected" if mode == "outlook" else "modeled"

    # County-specific section (shown when a county is selected).
    county_sections: list[SitrepSection] = []
    if selected is not None:
        rank = ranked.index(selected) + 1
        bullets = [
            f"Risk score {int(round(float(selected['risk_score']) * 100))}% ({_band(float(selected['risk_score']))}), "
            f"ranked #{rank} of {n:,} counties for {period_label}.",
            f"Expected property damage {_money(selected.get('expected_property_damage_usd', 0))}; "
            f"injuries {float(selected.get('expected_injuries', 0)):.1f}, "
            f"fatalities {float(selected.get('expected_fatalities', 0)):.2f}.",
        ]
        if selected.get("property_value_usd"):
            bullets.append(
                f"Typical home value {_money(selected['property_value_usd'])} "
                f"({horizon_note}); value at risk {_money(selected.get('value_at_risk_usd', 0))}."
            )
        county_sections.append(
            SitrepSection(title=f"Focus: {selected['county']}, {selected['state']}", bullets=bullets, citations=citations[:3])
        )

    if style == "insurance":
        summary = (
            f"Loss-oriented outlook for {scope}. Aggregate expected property damage {_money(total_prop)}; "
            f"{n_extreme} counties in Extreme and {n_high} in High risk."
        )
        sections = county_sections + [
            SitrepSection(
                title="Loss posture",
                bullets=[
                    f"Modeled property exposure: {_money(total_prop)} across {n:,} counties ({horizon_note}).",
                    f"Total value at risk (risk-weighted home value): {_money(total_var)}.",
                    f"Casualty exposure: {total_inj:.0f} injuries, {total_fat:.1f} fatalities expected.",
                ],
                citations=citations,
            ),
            SitrepSection(
                title="Claims triage priorities",
                bullets=[
                    f"Top concentration: {top_str}.",
                    f"Pre-stage adjusters for the {n_extreme + n_high} Extreme/High counties.",
                ],
                citations=citations,
            ),
        ]
    elif style == "public":
        summary = (
            f"Public safety outlook for {scope}. {n_extreme + n_high} counties show elevated severe-weather risk."
        )
        sections = county_sections + [
            SitrepSection(
                title="What to expect",
                bullets=[
                    f"Highest-risk areas: {top_str}.",
                    f"Across the region, {n_extreme} counties are at Extreme and {n_high} at High risk.",
                    "Review local alerts and preparedness guidance for the listed counties.",
                ],
                citations=citations,
            )
        ]
    else:  # eoc
        summary = (
            f"EOC operational picture for {scope}. {n_extreme} Extreme / {n_high} High-risk counties; "
            f"expected property impact {_money(total_prop)}."
        )
        sections = county_sections + [
            SitrepSection(
                title="Operational summary",
                bullets=[
                    f"Priority counties: {top_str}.",
                    f"Stage resources for {n_extreme + n_high} Extreme/High counties; expected casualties "
                    f"{total_inj:.0f} injuries / {total_fat:.1f} fatalities.",
                ],
                citations=citations,
            ),
            SitrepSection(
                title="Information gaps",
                bullets=[
                    f"Figures are {horizon_note} from {model_name}; confirm against live warnings before tasking.",
                    "Validate top-county estimates with on-the-ground reports as they arrive.",
                ],
                citations=citations,
            ),
        ]

    return SitrepResponse(summary=summary, sections=sections, citations=citations)
