"""
Program 2 of 4 - Data cleaning and transformation
Loads data/weather_raw.csv, cleans and reshapes it, shows before/after views, and saves
data/weather_clean.csv ready for the SQLite import (program 3) and dashboard (program 4).

Usage:
    python clean_weather.py
"""
# J-D Laurence

from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
RAW_CSV = DATA_DIR / "weather_raw.csv"
CLEAN_CSV = DATA_DIR / "weather_clean.csv"

# Text the site uses when a value is missing
MISSING_MARKERS = ["", "N/A", "n/a", "-", "--", "? Not available", "Not available"]

PRECIP_WORDS = r"rain|snow|drizzle|shower|thunder|sleet|hail|flurr"

# The site's words for how the temperature feels (as opposed to what the sky is doing)
FEEL_WORDS = {
    "frigid", "ice cold", "extremely cold", "cold", "very cold", "chilly", "quite cool",
    "cool", "refreshingly cool", "mild", "pleasantly warm", "warm", "hot", "very hot",
    "extremely hot", "sweltering heat", "scorching hot",
}


def show(df, title):
    """Print a compact snapshot of a DataFrame."""
    print(f"\n{'=' * 20} {title} {'=' * 20}")
    print(f"Shape: {df.shape}")
    print(df.head().to_string())
    print("\nMissing values per column:")
    print(df.isna().sum()[df.isna().sum() > 0].to_string() or "none")


def split_value_unit(series):
    """'84 °F' -> (84.0, 'F'); '29.86 "Hg' -> (29.86, '"Hg'). Returns two Series."""
    parts = series.str.extract(r"(?P<value>-?\d+(?:\.\d+)?)\s*(?P<unit>.*)")
    unit = parts["unit"].str.replace("°", "", regex=False).str.strip().fillna("").astype(object)
    value = pd.to_numeric(parts["value"], errors="coerce").astype(float)
    return value, unit


def to_celsius(value, unit):
    """Convert a value to °C, whichever of °C / °F the site served."""
    return np.where(unit == "F", (value - 32) * 5 / 9, value)


def main():
    raw = pd.read_csv(RAW_CSV)
    show(raw, "BEFORE CLEANING (raw)")
    print(f"Exact duplicate rows: {raw.duplicated().sum()}")

    df = raw.copy()

    # 1. Tidy text: strip whitespace and turn the site's "missing" markers into real NaN
    text_cols = df.select_dtypes(include=["object", "string"]).columns
    df[text_cols] = df[text_cols].apply(lambda s: s.astype("string").str.strip())
    df[text_cols] = df[text_cols].replace(MISSING_MARKERS, np.nan)

    # 2. Duplicates: the same city report should appear only once
    df = df.drop_duplicates()
    df = df.drop_duplicates(subset=["city_url", "latest_report", "local_time"], keep="last")

    # 3. Rows that are unusable without a city or a temperature are dropped
    df = df.dropna(subset=["city", "temperature"])

    # 4. Temperatures -> numbers in both °C and °F (whatever unit the site served)
    for col in ["temperature", "feels_like", "dew_point"]:
        value, unit = split_value_unit(df[col].astype("string"))
        df[f"{col}_c"] = to_celsius(value, unit).round(1)
        df[f"{col}_f"] = np.where(unit == "C", value * 9 / 5 + 32, value).round(1)

    # 5. Today's forecast "91 / 80 °F" -> high and low in °C
    fc = df["forecast"].astype("string").str.extract(
        r"(?P<high>-?\d+)\s*/\s*(?P<low>-?\d+)\s*°?(?P<unit>[CF])")
    for part in ["high", "low"]:
        df[f"forecast_{part}_c"] = to_celsius(pd.to_numeric(fc[part]).astype(float),
                                                  fc["unit"].fillna("").astype(object)).round(1)

    # 6. Wind "14 mph" or "22 km/h" -> km/h (blank where the site said "Not available")
    wind_value, wind_unit = split_value_unit(df["wind"].astype("string"))
    df["wind_kmh"] = np.where(wind_unit == "mph", wind_value * 1.609, wind_value).round(1)

    # 7. Other measurements -> plain numbers in metric units
    df["humidity_pct"] = pd.to_numeric(df["humidity"].astype("string").str.rstrip("%"), errors="coerce")
    pressure_value, pressure_unit = split_value_unit(df["pressure"].astype("string"))
    df["pressure_mbar"] = np.where(pressure_unit == '"Hg', pressure_value * 33.8639,
                                   pressure_value).round(1)
    vis_value, vis_unit = split_value_unit(df["visibility"].astype("string"))
    df["visibility_km"] = np.where(vis_unit == "mi", vis_value * 1.609, vis_value).round(1)

    # 8. Condition "Passing clouds. Cool" -> sky ("Passing clouds") + feel ("Cool") + a
    #    precipitation flag. Some conditions are only a feel word ("Mild"), so sky is unknown.
    parts = df["condition"].astype("string").str.split(".", n=1, expand=True)
    first = parts[0].str.strip()
    second = parts[1].str.strip() if 1 in parts.columns else pd.Series(pd.NA, index=df.index)
    first_is_feel = first.str.lower().isin(FEEL_WORDS)
    df["sky"] = first.where(~first_is_feel, "Not stated")
    df["feel"] = first.where(first_is_feel, second.where(second.str.lower().isin(FEEL_WORDS)))
    df["is_precipitating"] = df["condition"].astype("string").str.contains(PRECIP_WORDS, case=False, na=False)

    # 9. Times: when the report was issued, when we scraped it, and the city's local hour
    df["latest_report"] = pd.to_datetime(df["latest_report"], format="%b %d, %Y at %I:%M %p",
                                         errors="coerce")
    df["scraped_at_utc"] = pd.to_datetime(df["scraped_at_utc"], utc=True, errors="coerce")
    local = df["local_time"].astype("string").str.extract(r"(?P<day>\w{3})\s+(?P<clock>\d{1,2}:\d{2}\s*[ap]m)")
    df["local_day"] = local["day"]
    df["local_hour"] = pd.to_datetime(local["clock"], format="%I:%M %p", errors="coerce").dt.hour
    df["is_daytime"] = df["local_hour"].between(7, 18)

    # 10. Group temperatures into bands for later charts
    df["temp_band"] = pd.cut(df["temperature_c"], bins=[-60, 0, 10, 20, 30, 60], right=False,
                             labels=["Below 0°C", "0-10°C", "10-20°C", "20-30°C", "Above 30°C"])

    # 11. Keep tidy, analysis-ready columns in a sensible order
    clean = df[[
        "city", "country", "city_url", "station",
        "sky", "feel", "condition", "is_precipitating",
        "temperature_c", "temperature_f", "feels_like_c", "feels_like_f",
        "forecast_high_c", "forecast_low_c", "dew_point_c", "temp_band",
        "humidity_pct", "pressure_mbar", "visibility_km", "wind_kmh",
        "local_day", "local_hour", "is_daytime", "latest_report", "scraped_at_utc",
    ]].sort_values(["country", "city"]).reset_index(drop=True)

    show(clean, "AFTER CLEANING")
    print(f"\nRows: {len(raw)} raw -> {len(clean)} clean")

    # A first look at the data: groupings that the dashboard will build on
    print("\nCities per temperature band:")
    print(clean["temp_band"].value_counts().sort_index().to_string())
    print("\nAverage conditions by sky type (5 most common):")
    top_skies = clean["sky"].value_counts().head(5).index
    print(clean[clean["sky"].isin(top_skies)]
          .groupby("sky")[["temperature_c", "humidity_pct", "wind_kmh"]]
          .mean().round(1).to_string())
    print("\nWarmest 5 and coldest 5 cities:")
    ranked = clean.sort_values("temperature_c")[["city", "country", "temperature_c"]]
    print(pd.concat([ranked.tail(5), ranked.head(5)]).to_string(index=False))

    clean.to_csv(CLEAN_CSV, index=False)
    print(f"\nSaved {CLEAN_CSV.name}")


if __name__ == "__main__":
    main()
