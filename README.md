# World Weather Scraper

A Code the Dream web scraping capstone project. It scrapes current weather conditions for about 140 world cities from [timeanddate.com](https://www.timeanddate.com/weather/), cleans the data with pandas, stores it in SQLite and shows it in an interactive Streamlit dashboard.

![World Weather Dashboard: rankings tab with sidebar filters](docs/dashboard.png)

## Project stages

| # | Program | What it does | Status |
|---|---------|--------------|--------|
| 1 | `scrape_weather.py` | Selenium scraper: overview table plus each city's detail page → `data/weather_raw.csv` | Done |
| 2 | `clean_weather.py` | Cleans and transforms the raw data → `data/weather_clean.csv` | Done |
| 3 | `load_weather_db.py` | Loads the raw and cleaned CSVs into SQLite → `data/weather.db` | Done |
| 4 | `streamlit_app.py` | Interactive Streamlit dashboard reading `data/weather.db` | Done |

## Setup

Requires Python 3.11+ and Google Chrome.

```bash
git clone <this repo's URL>
cd <repo folder>
python -m venv .venv
# Windows (Git Bash):  source .venv/Scripts/activate
# macOS / Linux:       source .venv/bin/activate
pip install -r requirements.txt
```

## Running

```bash
python scrape_weather.py              # full run: overview + ~140 city pages, about 7-8 minutes
python scrape_weather.py --limit 10   # quick test: overview + first 10 city pages
python clean_weather.py               # clean the raw data and print before/after summaries
python load_weather_db.py             # import both CSVs into data/weather.db (safe to re-run)
streamlit run streamlit_app.py        # open the dashboard at http://localhost:8501
```

The database is committed, so the dashboard runs straight after `pip install` without scraping first.

Each scrape **appends** a new snapshot to `data/weather_raw.csv`, so running it at different times of day builds up a history. Cities scraped in the last 45 minutes are skipped, and the same report is never stored twice.

## What gets scraped

**Overview page** (`/weather/`): city, country, link to the city page, condition text, temperature, wind speed, local time.

**City pages** (e.g. `/weather/ghana/accra`): feels-like temperature, today's forecast high/low, weather station, time of the latest report, visibility, pressure, humidity and dew point.

## Cleaning steps (`clean_weather.py`)

1. Strip whitespace and turn the site's "Not available" markers into real missing values
2. Drop exact duplicates and repeated reports for the same city
3. Drop rows with no city or temperature
4. Split values from units (`"84 °F"`, `"29.86 \"Hg"`, `"14 mph"`) and convert to numbers in metric units (temperatures are also kept in °F)
5. Split the condition text into `sky` ("Passing clouds") and `feel` ("Cool"), and add an `is_precipitating` flag
6. Parse report times and local hours; add `is_daytime`
7. Group temperatures into bands for charting
8. Print before/after snapshots and first groupings (cities per temperature band, averages by sky type, warmest and coldest cities)

## Database (`load_weather_db.py`)

| Table | Contents |
|-------|----------|
| `raw_weather` | The raw scrape exactly as scraped (all text), replaced on each run |
| `cities` | One row per city: city, country, link. `UNIQUE (city, country)` |
| `observations` | One row per weather report, with `city_id` as a foreign key to `cities`. `UNIQUE (city_id, latest_report)` |

`cities` → `observations` is one-to-many: each city collects many reports as the scraper is re-run. | View | Contents |
|------|----------|
| `latest_weather` | Each city's most recent report, picked with `ROW_NUMBER() OVER (PARTITION BY city_id ORDER BY latest_report DESC)` |
| `country_summary` | Average, min and max temperature, humidity and rain count per country, for countries with 2+ cities (`GROUP BY` + `HAVING`) |


Indexes on `observations(latest_report)` and `cities(country)` speed up the dashboard's filters.

The UNIQUE constraints plus `INSERT OR IGNORE` mean re-running the import adds only new reports and never duplicates. Foreign keys are switched on with `PRAGMA foreign_keys = 1`.

## Dashboard (`streamlit_app.py`)

**Sidebar filters** (every number and chart responds to them): snapshot (a single scraper run, or each city's newest report), °C/°F, countries, temperature range, sky conditions, rain/snow only, and local day or night.

**Top row:** cities shown, average temperature, warmest and coldest city, and the share with rain or snow.

| Tab | What it shows |
|-----|---------------|
| World map | Choropleth of average temperature per country, with the cities listed on hover |
| Rankings | Top-N warmest or coldest cities (actual or feels-like, N set by a slider), plus the `country_summary` view |
| Conditions | Temperature vs humidity scatter (colour by band, sky or day/night; dot size = wind), cities per sky type, and a temperature histogram split by day and night |
| Change over time | Temperature lines across snapshots for chosen cities, and the 15 biggest swings |
| Data | The filtered rows as a table, with a CSV download |

Data is read once with `pd.read_sql_query` and cached with `@st.cache_data`, so changing a filter only re-filters the DataFrame in memory.

## Scraping responsibly

- timeanddate.com's `robots.txt` allows `/weather/` pages for all user agents. It only blocks sorted and `?hd=` variants, which this project never requests.
- The scraper pauses between every page (`--delay`, default 2 seconds), retries a failed page at most twice with a growing wait, and never requests the same page twice in one run.
- A standard browser user-agent header is sent, because headless Chrome identifies itself as "HeadlessChrome" and some sites serve such browsers a different page.
- Scraping is frail: if timeanddate changes its page layout, the CSS selectors in `scrape_weather.py` will need updating. Missing elements are recorded as blanks rather than crashing the run.
