from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb


@dataclass(frozen=True)
class Warehouse:
    db_path: Path

    def connect(self) -> duckdb.DuckDBPyConnection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(self.db_path))
        con.execute("PRAGMA threads=4;")
        return con


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    # We create tables lazily on first ingest to avoid hard-coding schema.
    con.execute("CREATE TABLE IF NOT EXISTS storm_details(year INTEGER, _ingested_at TIMESTAMP, raw JSON);")
    con.execute("CREATE TABLE IF NOT EXISTS storm_locations(year INTEGER, _ingested_at TIMESTAMP, raw JSON);")
    con.execute("CREATE TABLE IF NOT EXISTS storm_fatalities(year INTEGER, _ingested_at TIMESTAMP, raw JSON);")

