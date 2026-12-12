"""
Program 1 of 4 - Web scraping
Scrapes current weather for ~140 world cities from timeanddate.com and appends
the raw results to data/weather_raw.csv.

Two levels of scraping:
  1. The overview page (https://www.timeanddate.com/weather/) - one table row per city:
     city, country, condition, temperature, wind, local time, and the link to the city page.
  2. Each city's own page (e.g. /weather/ghana/accra) - extra detail: feels-like temperature,
     today's forecast high/low, humidity, pressure, visibility, dew point, weather station,
     and the time of the latest report.

Ethics: timeanddate.com's robots.txt allows /weather/ pages for all user agents (it only blocks
sorted/"?hd=" variants, which this script never requests). The script pauses between every city
page (default 2 seconds) and skips cities it already scraped recently.

Usage:
    python scrape_weather.py                # overview + every city page (about 7-8 minutes)
    python scrape_weather.py --limit 10     # overview + first 10 city pages (quick test)
    python scrape_weather.py --delay 3      # slower, even more polite
"""

# J-D Laurence

import argparse
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep

import pandas as pd
from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

BASE_URL = "https://www.timeanddate.com"
OVERVIEW_URL = BASE_URL + "/weather/"
DATA_DIR = Path(__file__).resolve().parent / "data"
RAW_CSV = DATA_DIR / "weather_raw.csv"

# Headless Chrome announces itself as "HeadlessChrome" in its user-agent header, which some sites
# treat as a bot and serve a different page to. We send an ordinary desktop Chrome user agent.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Weather reports are issued roughly hourly, so re-scraping a city within this window is redundant.
RESCRAPE_AFTER = timedelta(minutes=45)


# ---------------------------------------------------------------- browser setup

def make_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(f"--user-agent={USER_AGENT}")
    return webdriver.Chrome(service=ChromeService(ChromeDriverManager().install()), options=options)


def get_page_with_retries(driver, url, wait_for_css, max_attempts=3):
    """Load url and wait until wait_for_css appears. Retry with a growing pause on failure."""
    for attempt in range(1, max_attempts + 1):
        try:
            driver.get(url)
            # Pages fill in with JavaScript, so wait for the element we need rather than
            # assuming it is there as soon as get() returns.
            WebDriverWait(driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, wait_for_css))
            )
            return True
        except (TimeoutException, WebDriverException) as e:
            print(f"  attempt {attempt} for {url} failed: {type(e).__name__}")
            if attempt < max_attempts:
                sleep(2 * attempt)  # 2 s, then 4 s
    print(f"  giving up on {url}")
    return False


# ---------------------------------------------------------------- helpers for missing tags

def text_or_none(parent, css):
    """Text of the first element matching css, or None if the tag is missing or empty."""
    found = parent.find_elements(By.CSS_SELECTOR, css)  # empty list instead of an exception
    if not found:
        return None
    text = found[0].get_attribute("textContent").strip()
    return text or None


def wind_speed(text):
    """'14 mphFrom South' -> '14 mph'; '? Not available' -> None."""
    match = re.search(r"\d+(?:\.\d+)?\s*(?:mph|km/h|m/s|knots|kt)", text or "")
    return match.group(0) if match else None


# ---------------------------------------------------------------- level 1: overview table

def scrape_overview(driver):
    """Return one dict per city row in the overview table."""
    rows = driver.find_elements(By.CSS_SELECTOR, "table tbody tr")
    print(f"Overview: found {len(rows)} city rows")
    cities = []
    for row in rows:
        links = row.find_elements(By.CSS_SELECTOR, "td.tad-weather-table__city-cell a")
        if not links:
            continue  # not a city row (e.g. a spacer) - skip it
        cities.append({
            "city": links[0].text.strip(),
            "country": text_or_none(row, "td.tad-weather-table__country-cell"),
            "city_url": links[0].get_attribute("href"),
            "condition": text_or_none(row, ".tad-weather-table__conditions-text"),
            "temperature": text_or_none(row, "td.tad-weather-table__temperature-cell"),
            # The wind cell also holds an arrow icon with a label ("From South"), and shows
            # "? Not available" when there is no reading - so keep only the speed, if any
            "wind": wind_speed(text_or_none(row, "td.tad-weather-table__wind-cell")),
            "local_time": text_or_none(row, ".tad-weather-table__row-time-value"),
        })
    return cities


# ---------------------------------------------------------------- level 2: city detail pages

QLOOK_PATTERNS = {
    "feels_like": r"Feels Like:\s*([-\d.]+\s*°[CF])",
    "forecast": r"Forecast:\s*([-\d.]+\s*/\s*[-\d.]+\s*°[CF])",
}


def scrape_city_details(driver):
    """Read the 'Now' panel and the facts table on a city page that is already loaded."""
    details = {}

    # The "Now" panel holds Feels Like and today's forecast as free text
    qlook = text_or_none(driver, "#qlook") or ""
    qlook = qlook.replace("\xa0", " ")  # the site uses non-breaking spaces before units
    for key, pattern in QLOOK_PATTERNS.items():
        match = re.search(pattern, qlook)
        details[key] = match.group(1) if match else None

    # The facts table is <tr><th>Label: </th><td>value</td></tr> - read it into a dict so a
    # missing or re-ordered row doesn't break anything
    facts = {}
    for tr in driver.find_elements(By.CSS_SELECTOR, ".bk-focus table.table--left tr"):
        label = text_or_none(tr, "th")
        value = text_or_none(tr, "td")
        if label:
            facts[label.rstrip(": ").strip()] = value.replace("\xa0", " ") if value else None

    details["station"] = facts.get("Location")
    details["latest_report"] = facts.get("Latest Report")
    details["visibility"] = facts.get("Visibility")
    details["pressure"] = facts.get("Pressure")
    details["humidity"] = facts.get("Humidity")
    details["dew_point"] = facts.get("Dew Point")
    return details


# ---------------------------------------------------------------- avoid redundant requests

def recently_scraped_urls(existing):
    """City URLs already scraped within RESCRAPE_AFTER - no need to request them again."""
    if existing.empty:
        return set()
    scraped = pd.to_datetime(existing["scraped_at_utc"], utc=True, errors="coerce")
    cutoff = datetime.now(timezone.utc) - RESCRAPE_AFTER
    return set(existing.loc[scraped >= cutoff, "city_url"])


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="Scrape world weather from timeanddate.com")
    parser.add_argument("--limit", type=int, default=None, help="only fetch this many city pages")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds to pause between pages")
    args = parser.parse_args()

    DATA_DIR.mkdir(exist_ok=True)
    existing = pd.read_csv(RAW_CSV) if RAW_CSV.exists() else pd.DataFrame()
    skip_urls = recently_scraped_urls(existing)

    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_rows = []
    driver = make_driver()
    try:
        if not get_page_with_retries(driver, OVERVIEW_URL, "table tbody tr"):
            print("Could not load the overview page - stopping.")
            return
        cities = scrape_overview(driver)

        # De-duplicate city URLs so no page is requested twice in one run
        seen = set()
        to_visit = []
        for city in cities:
            if city["city_url"] in seen:
                continue
            seen.add(city["city_url"])
            if city["city_url"] in skip_urls:
                continue
            to_visit.append(city)
        print(f"{len(cities) - len(to_visit)} cities skipped (already scraped in the last "
              f"{int(RESCRAPE_AFTER.total_seconds() // 60)} minutes or duplicated)")
        if args.limit is not None:
            to_visit = to_visit[: args.limit]

        for i, city in enumerate(to_visit, start=1):
            sleep(args.delay)  # be polite: never hammer the server
            print(f"[{i}/{len(to_visit)}] {city['city']}, {city['country']}")
            if get_page_with_retries(driver, city["city_url"], "#qlook"):
                details = scrape_city_details(driver)
            else:
                details = {}  # keep the overview data even if the detail page failed
            new_rows.append({**city, **details, "scraped_at_utc": scraped_at})
    except Exception as e:
        print(f"Unexpected error: {type(e).__name__} {e}")
    finally:
        driver.quit()

    if not new_rows:
        print("No new rows scraped.")
        return

    new_df = pd.DataFrame(new_rows)
    combined = pd.concat([existing, new_df], ignore_index=True)
    # The same report for the same city should only be stored once
    before = len(combined)
    combined = combined.drop_duplicates(subset=["city_url", "latest_report", "local_time"])
    combined.to_csv(RAW_CSV, index=False)
    print(f"Added {len(new_df)} rows ({before - len(combined)} duplicates dropped). "
          f"{RAW_CSV.name} now has {len(combined)} rows.")


if __name__ == "__main__":
    main()
