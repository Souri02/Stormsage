from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb


@dataclass(frozen=True)
class FeatureBuildResult:
    table: str
    rows: int


def _agg_sql_from_tmp_details() -> str:
    return """
        WITH base AS (
          SELECT
            CAST(begin_yearmonth/100 AS INTEGER) AS year,
            CAST(begin_yearmonth%100 AS INTEGER) AS month,
            state,
            LPAD(CAST(state_fips AS VARCHAR), 2, '0') || LPAD(CAST(cz_fips AS VARCHAR), 3, '0') AS geoid,
            cz_name AS county,
            event_type,
            COALESCE(injuries_direct, 0) + COALESCE(injuries_indirect, 0) AS injuries,
            COALESCE(deaths_direct, 0) + COALESCE(deaths_indirect, 0) AS fatalities,
            damage_property,
            damage_crops
          FROM tmp_details
          WHERE cz_type = 'C' AND begin_yearmonth IS NOT NULL AND state_fips IS NOT NULL AND cz_fips IS NOT NULL
        ),
        dmg AS (
          SELECT
            *,
            CASE
              WHEN damage_property IS NULL OR damage_property = '' THEN 0
              WHEN RIGHT(UPPER(damage_property), 1) = 'K' THEN TRY_CAST(REPLACE(UPPER(damage_property), 'K', '') AS DOUBLE) * 1000
              WHEN RIGHT(UPPER(damage_property), 1) = 'M' THEN TRY_CAST(REPLACE(UPPER(damage_property), 'M', '') AS DOUBLE) * 1000000
              WHEN RIGHT(UPPER(damage_property), 1) = 'B' THEN TRY_CAST(REPLACE(UPPER(damage_property), 'B', '') AS DOUBLE) * 1000000000
              ELSE TRY_CAST(damage_property AS DOUBLE)
            END AS property_damage_usd,
            CASE
              WHEN damage_crops IS NULL OR damage_crops = '' THEN 0
              WHEN RIGHT(UPPER(damage_crops), 1) = 'K' THEN TRY_CAST(REPLACE(UPPER(damage_crops), 'K', '') AS DOUBLE) * 1000
              WHEN RIGHT(UPPER(damage_crops), 1) = 'M' THEN TRY_CAST(REPLACE(UPPER(damage_crops), 'M', '') AS DOUBLE) * 1000000
              WHEN RIGHT(UPPER(damage_crops), 1) = 'B' THEN TRY_CAST(REPLACE(UPPER(damage_crops), 'B', '') AS DOUBLE) * 1000000000
              ELSE TRY_CAST(damage_crops AS DOUBLE)
            END AS crop_damage_usd
          FROM base
        )
        SELECT
          year,
          month,
          geoid,
          state,
          county,
          COUNT(*) AS event_count,
          SUM(injuries) AS injuries,
          SUM(fatalities) AS fatalities,
          SUM(COALESCE(property_damage_usd, 0)) AS property_damage_usd,
          SUM(COALESCE(crop_damage_usd, 0)) AS crop_damage_usd
        FROM dmg
        GROUP BY 1,2,3,4,5;
    """


def build_monthly_county_agg(
    con: duckdb.DuckDBPyConnection,
    *,
    details_csv_gz: Path,
    out_table: str = "county_monthly",
    append: bool = False,
) -> FeatureBuildResult:
    """
    Creates a county-month aggregate table from StormEvents_details.

    Key fields used (from NOAA bulk export):
      - YEAR, MONTH_NAME, BEGIN_YEARMONTH, STATE, STATE_FIPS, CZ_TYPE, CZ_FIPS, CZ_NAME
      - INJURIES_DIRECT/INDIRECT, DEATHS_DIRECT/INDIRECT, DAMAGE_PROPERTY, DAMAGE_CROPS

    NOTE: We restrict to CZ_TYPE='C' (county). Zones ('Z') are excluded in MVP.
    """
    con.execute("DROP TABLE IF EXISTS tmp_details;")
    con.execute(
        """
        CREATE TEMP TABLE tmp_details AS
        SELECT * FROM read_csv_auto(?, compression='gzip', sample_size=-1, ignore_errors=true);
        """,
        [str(details_csv_gz)],
    )

    agg_sql = _agg_sql_from_tmp_details()
    if append:
        con.execute("DROP TABLE IF EXISTS tmp_year_agg;")
        con.execute(f"CREATE TEMP TABLE tmp_year_agg AS {agg_sql}")
        con.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {out_table} AS
            SELECT * FROM tmp_year_agg WHERE 1=0;
            """
        )
        years = [int(r[0]) for r in con.execute("SELECT DISTINCT year FROM tmp_year_agg;").fetchall()]
        if years:
            con.execute(f"DELETE FROM {out_table} WHERE year IN ({','.join(map(str, years))});")
        con.execute(f"INSERT INTO {out_table} SELECT * FROM tmp_year_agg;")
    else:
        con.execute(f"CREATE OR REPLACE TABLE {out_table} AS {agg_sql}")
    rows = con.execute(f"SELECT COUNT(*) FROM {out_table};").fetchone()[0]
    return FeatureBuildResult(table=out_table, rows=int(rows))


def build_training_matrix(con: duckdb.DuckDBPyConnection, *, src_table: str = "county_monthly") -> None:
    """
    Builds a simple lag-feature training table:
      - Targets: next-month property/crop/injuries/fatalities
      - Features: current-month + 1-month lag + 3-month rolling mean (where available)
    """
    con.execute(
        f"""
        CREATE OR REPLACE TABLE train_matrix AS
        WITH ordered AS (
          SELECT
            *,
            (year * 12 + month) AS t
          FROM {src_table}
        ),
        feats AS (
          SELECT
            geoid,
            state,
            county,
            year,
            month,
            t,
            event_count AS event_count_t,
            property_damage_usd AS prop_t,
            crop_damage_usd AS crop_t,
            injuries AS inj_t,
            fatalities AS fat_t,
            LAG(event_count) OVER w AS event_count_l1,
            LAG(property_damage_usd) OVER w AS prop_l1,
            LAG(crop_damage_usd) OVER w AS crop_l1,
            LAG(injuries) OVER w AS inj_l1,
            LAG(fatalities) OVER w AS fat_l1,
            AVG(event_count) OVER w3 AS event_count_rm3,
            AVG(property_damage_usd) OVER w3 AS prop_rm3,
            AVG(crop_damage_usd) OVER w3 AS crop_rm3,
            AVG(injuries) OVER w3 AS inj_rm3,
            AVG(fatalities) OVER w3 AS fat_rm3
          FROM ordered
          WINDOW
            w AS (PARTITION BY geoid ORDER BY t),
            w3 AS (PARTITION BY geoid ORDER BY t ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
        ),
        labeled AS (
          SELECT
            *,
            LEAD(prop_t) OVER (PARTITION BY geoid ORDER BY t) AS prop_next,
            LEAD(crop_t) OVER (PARTITION BY geoid ORDER BY t) AS crop_next,
            LEAD(inj_t) OVER (PARTITION BY geoid ORDER BY t) AS inj_next,
            LEAD(fat_t) OVER (PARTITION BY geoid ORDER BY t) AS fat_next
          FROM feats
        )
        SELECT
          geoid, state, county, year, month,
          event_count_t, prop_t, crop_t, inj_t, fat_t,
          COALESCE(event_count_l1, 0) AS event_count_l1,
          COALESCE(prop_l1, 0) AS prop_l1,
          COALESCE(crop_l1, 0) AS crop_l1,
          COALESCE(inj_l1, 0) AS inj_l1,
          COALESCE(fat_l1, 0) AS fat_l1,
          COALESCE(event_count_rm3, event_count_t) AS event_count_rm3,
          COALESCE(prop_rm3, prop_t) AS prop_rm3,
          COALESCE(crop_rm3, crop_t) AS crop_rm3,
          COALESCE(inj_rm3, inj_t) AS inj_rm3,
          COALESCE(fat_rm3, fat_t) AS fat_rm3,
          prop_next, crop_next, inj_next, fat_next
        FROM labeled
        WHERE prop_next IS NOT NULL;
        """
    )

