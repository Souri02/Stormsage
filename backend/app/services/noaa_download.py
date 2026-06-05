from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import requests


NCEI_BASE = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles"
NCDC_MIRROR_BASE = "https://www1.ncdc.noaa.gov/pub/data/swdi/stormevents/csvfiles"


@dataclass(frozen=True)
class NoaaFileSpec:
    table: str  # details | locations | fatalities
    year: int
    created: str  # yyyymmdd

    def filename(self) -> str:
        return f"StormEvents_{self.table}-ftp_v1.0_d{self.year}_c{self.created}.csv.gz"


def _download(url: str, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        with tmp.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
        tmp.replace(out_path)


_DETAILS_RE = re.compile(r"StormEvents_details-ftp_v1\.0_d(\d{4})_c(\d{8})\.csv\.gz")


def list_available_years(*, use_mirror: bool = False) -> dict[int, str]:
    """
    Returns {year: created_stamp} for every Storm Events details file on NOAA bulk FTP.
    Range is typically 1950 through the current year (partial for in-progress year).
    """
    base = NCDC_MIRROR_BASE if use_mirror else NCEI_BASE
    resp = requests.get(base, timeout=60)
    resp.raise_for_status()
    html = resp.text
    catalog: dict[int, str] = {}
    for year_s, created in _DETAILS_RE.findall(html):
        y = int(year_s)
        if y not in catalog or created > catalog[y]:
            catalog[y] = created
    return dict(sorted(catalog.items()))


def download_year_bundle(
    out_dir: Path,
    year: int,
    created: str | None = None,
    use_mirror: bool = False,
) -> dict[str, str]:
    """
    Downloads the 3 Storm Events tables for a given year (details/locations/fatalities).
    Notes:
      - NOAA refreshes monthly; the 'created' stamp identifies a specific export snapshot.
      - If created is omitted, the latest stamp for that year is resolved from the bulk index.
    """
    if created is None:
        created = list_available_years(use_mirror=use_mirror)[year]
    base = NCDC_MIRROR_BASE if use_mirror else NCEI_BASE
    outputs: dict[str, str] = {}
    for table in ("details", "locations", "fatalities"):
        spec = NoaaFileSpec(table=table, year=year, created=created)
        url = f"{base}/{spec.filename()}"
        out_path = out_dir / spec.filename()
        if not out_path.exists():
            _download(url, out_path)
        outputs[table] = str(out_path)
    return outputs


def download_years_bundle(
    out_dir: Path,
    years: list[int],
    *,
    use_mirror: bool = False,
) -> dict[int, dict[str, str]]:
    catalog = list_available_years(use_mirror=use_mirror)
    missing = [y for y in years if y not in catalog]
    if missing:
        raise ValueError(f"Years not available on NOAA bulk index: {missing}")
    return {year: download_year_bundle(out_dir, year=year, created=catalog[year], use_mirror=use_mirror) for year in years}

