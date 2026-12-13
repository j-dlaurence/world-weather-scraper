"""
Program 3 of 4 - Load the weather data into SQLite
Imports data/weather_raw.csv and data/weather_clean.csv into data/weather.db.

Tables:
    raw_weather   - the raw scrape exactly as scraped (all text), replaced on every run
    cities        - one row per city (city, country, link to its page)
    observations  - one row per weather report, linked to its city by a foreign key

cities -> observations is one-to-many: each city has many reports over time, so the
foreign key (city_id) lives in observations. A report is identified by its city and
the time of the report, so re-running the import never stores the same report twice,
and new snapshots from later scrapes are simply added.

Usage:
    python load_weather_db.py
"""
# J-D Laurence

import sqlite3
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
RAW_CSV = DATA_DIR / "weather_raw.csv"
CLEAN_CSV = DATA_DIR / "weather_clean.csv"
DB_PATH = DATA_DIR / "weather.db"

# Columns copied from the clean CSV into the observations table (everything except
# city, country and city_url, which live in the cities table)
OBS_COLUMNS = [
    "station", "sky", "feel", "condition", "is_precipitating",
    "temperature_c", "temperature_f", "feels_like_c", "feels_like_f",
    "forecast_high_c", "forecast_low_c", "dew_point_c", "temp_band",
    "humidity_pct", "pressure_mbar", "visibility_km", "wind_kmh",
    "local_day", "local_hour", "is_daytime", "latest_report", "scraped_at_utc",
]


def create_tables(cursor):
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS cities (
        city_id INTEGER PRIMARY KEY,
        city TEXT NOT NULL,
        country TEXT NOT NULL,
        city_url TEXT,
        UNIQUE (city, country)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS observations (
        observation_id INTEGER PRIMARY KEY,
        city_id INTEGER NOT NULL,
        station TEXT,
        sky TEXT,
        feel TEXT,
        condition TEXT,
        is_precipitating INTEGER,      -- SQLite has no boolean type: 0 / 1
        temperature_c REAL NOT NULL,
        temperature_f REAL,
        feels_like_c REAL,
        feels_like_f REAL,
        forecast_high_c REAL,
        forecast_low_c REAL,
        dew_point_c REAL,
        temp_band TEXT,
        humidity_pct INTEGER,
        pressure_mbar REAL,
        visibility_km REAL,
        wind_kmh REAL,
        local_day TEXT,
        local_hour INTEGER,
        is_daytime INTEGER,
        latest_report TEXT NOT NULL,   -- ISO text dates sort and compare correctly
        scraped_at_utc TEXT,
        UNIQUE (city_id, latest_report),
        FOREIGN KEY (city_id) REFERENCES cities (city_id)
    )
    """)


def load_raw(conn):
    """The raw table is just a copy of the CSV, so pandas can create it."""
    raw = pd.read_csv(RAW_CSV, dtype=str)
    raw.to_sql("raw_weather", conn, if_exists="replace", index=False)
    return len(raw)


def load_clean(cursor):
    clean = pd.read_csv(CLEAN_CSV)

    # Booleans -> 0/1, and NaN -> None so SQLite stores a real NULL
    for col in ["is_precipitating", "is_daytime"]:
        clean[col] = clean[col].astype(int)
    clean = clean.astype(object).where(clean.notna(), None)

    # 1. cities: INSERT OR IGNORE skips cities that are already there (UNIQUE city+country)
    city_rows = clean[["city", "country", "city_url"]].drop_duplicates(["city", "country"])
    cursor.executemany(
        "INSERT OR IGNORE INTO cities (city, country, city_url) VALUES (?, ?, ?)",
        city_rows.itertuples(index=False, name=None),
    )

    # 2. look up each city's primary key to use as the foreign key
    cursor.execute("SELECT city_id, city, country FROM cities")
    city_ids = {(city, country): city_id for city_id, city, country in cursor.fetchall()}
    clean["city_id"] = [city_ids[(c, k)] for c, k in zip(clean["city"], clean["country"])]

    # 3. observations: INSERT OR IGNORE skips reports already stored (UNIQUE city_id+latest_report)
    columns = ["city_id"] + OBS_COLUMNS
    placeholders = ", ".join("?" * len(columns))
    before = cursor.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    cursor.executemany(
        f"INSERT OR IGNORE INTO observations ({', '.join(columns)}) VALUES ({placeholders})",
        clean[columns].itertuples(index=False, name=None),
    )
    after = cursor.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    return len(city_rows), after - before, after


def check(conn):
    """Read a JOIN back into pandas to show the import worked."""
    sql = """
        SELECT c.city, c.country, o.temperature_c, o.sky, o.humidity_pct, o.latest_report
        FROM observations o
        JOIN cities c ON o.city_id = c.city_id
        ORDER BY o.temperature_c DESC
        LIMIT 5
    """
    print("\nWarmest 5 reports in the database:")
    print(pd.read_sql_query(sql, conn).to_string(index=False))

    print("\nRows per table:")
    for table in ["raw_weather", "cities", "observations"]:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<13} {count}")


def main():
    conn = None
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("PRAGMA foreign_keys = 1")
            cursor = conn.cursor()
            create_tables(cursor)

            raw_count = load_raw(conn)
            print(f"raw_weather: loaded {raw_count} rows from {RAW_CSV.name}")

            n_cities, added, total = load_clean(cursor)
            print(f"observations: {added} new reports added ({total} in total, "
                  f"{n_cities} cities in this file)")
            conn.commit()

            check(conn)
    except FileNotFoundError as e:
        print(f"Missing CSV - run scrape_weather.py and clean_weather.py first. ({e})")
    except sqlite3.Error as e:
        print(f"Database error: {e}")
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
