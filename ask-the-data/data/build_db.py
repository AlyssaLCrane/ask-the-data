"""Build the Ask the Data database from the CDC PLACES county CSV.

Usage:
    python data/build_db.py path/to/PLACES_County_Data.csv

Only the four counties that make up Kansas City, Missouri are loaded:
Jackson, Clay, Platte, and Cass.

Creates data/places.duckdb with three tables:
    county_measures    one row per county, measure, and value type (crude or age-adjusted)
    national_measures  the national (US) estimates included in the same file
    metric_dictionary  loaded from metrics/metric_dictionary.csv

Only the measures listed in the metric dictionary are loaded. Adding a measure
means adding a row to the dictionary first, so every number the app can return
has a written definition.
"""

import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "places.duckdb"
DICTIONARY_PATH = ROOT / "metrics" / "metric_dictionary.csv"

# The counties that make up Kansas City, Missouri (FIPS codes)
PROJECT_COUNTIES = {
    "29095": "Jackson",
    "29047": "Clay",
    "29165": "Platte",
    "29037": "Cass",
}


def build(csv_path: str) -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = duckdb.connect(str(DB_PATH))

    con.execute(
        "CREATE TABLE metric_dictionary AS SELECT * FROM read_csv(?, header=true, all_varchar=true)",
        [str(DICTIONARY_PATH)],
    )

    con.execute(
        "CREATE TEMP TABLE raw AS SELECT * FROM read_csv(?, header=true, all_varchar=true)",
        [csv_path],
    )

    select_clean = """
        SELECT
            r.LocationID                                   AS county_fips,
            r.StateAbbr                                    AS state_abbr,
            r.StateDesc                                    AS state_name,
            r.LocationName                                 AS county_name,
            r.MeasureId                                    AS measure_id,
            CASE r.DataValueTypeID
                WHEN 'CrdPrv'    THEN 'crude'
                WHEN 'AgeAdjPrv' THEN 'age_adjusted'
            END                                            AS value_type,
            TRY_CAST(r.Data_Value AS DOUBLE)               AS value_pct,
            TRY_CAST(r.Low_Confidence_Limit AS DOUBLE)     AS ci_low_pct,
            TRY_CAST(r.High_Confidence_Limit AS DOUBLE)    AS ci_high_pct,
            CAST(r.Year AS INTEGER)                        AS data_year,
            TRY_CAST(REPLACE(r.TotalPopulation, ',', '') AS INTEGER)  AS total_population,
            TRY_CAST(REPLACE(r.TotalPop18plus, ',', '') AS INTEGER)   AS adult_population,
            r.Data_Value_Footnote                          AS footnote
        FROM raw r
        JOIN metric_dictionary d ON d.measure_id = r.MeasureId
    """

    fips_list = ", ".join(f"'{f}'" for f in PROJECT_COUNTIES)
    con.execute(f"CREATE TABLE county_measures AS {select_clean} AND r.LocationID IN ({fips_list})")
    con.execute(f"CREATE TABLE national_measures AS {select_clean} AND r.StateAbbr = 'US'")

    counts = con.execute(
        """
        SELECT count(*), count(DISTINCT county_fips), count(DISTINCT state_abbr), count(DISTINCT measure_id)
        FROM county_measures
        """
    ).fetchone()
    print(f"county_measures: {counts[0]:,} rows, {counts[1]} counties, {counts[3]} measures")
    if counts[1] != len(PROJECT_COUNTIES):
        raise SystemExit("Expected all four Kansas City counties; check the input file")
    print(f"Saved to {DB_PATH}")
    con.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(sys.argv[1])
