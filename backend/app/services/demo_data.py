from __future__ import annotations

import math
from hashlib import blake2b

from app.schemas import CountyForecast


_DEMO_COUNTIES = [
    ("01001", "AL", "Autauga"),
    ("06037", "CA", "Los Angeles"),
    ("12086", "FL", "Miami-Dade"),
    ("17031", "IL", "Cook"),
    ("36061", "NY", "New York"),
    ("48201", "TX", "Harris"),
]


def _stable_u01(key: str) -> float:
    h = blake2b(key.encode("utf-8"), digest_size=8).digest()
    n = int.from_bytes(h, "big")
    return (n % 10_000_000) / 10_000_000.0


def demo_county_forecast(year: int, month: int, state: str | None) -> list[CountyForecast]:
    items: list[CountyForecast] = []
    for geoid, st, county in _DEMO_COUNTIES:
        if state and st != state.upper():
            continue
        u = _stable_u01(f"{year}-{month}-{geoid}")
        risk = 0.15 + 0.85 * (0.5 * (1 + math.sin(6.2831 * u)))
        items.append(
            CountyForecast(
                geoid=geoid,
                state=st,
                county=county,
                risk_score=float(risk),
                expected_property_damage_usd=float(50_000 + 4_500_000 * risk),
                expected_crop_damage_usd=float(5_000 + 250_000 * risk),
                expected_injuries=float(0.2 + 8.0 * risk),
                expected_fatalities=float(0.01 + 0.6 * risk),
            )
        )
    return sorted(items, key=lambda x: x.risk_score, reverse=True)

