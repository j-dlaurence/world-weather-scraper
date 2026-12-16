"""
Program 4 of 4 - World Weather dashboard (Streamlit)
Reads data/weather.db (built by load_weather_db.py) and shows the scraped weather
as an interactive dashboard: filters in the sidebar, key numbers at the top, and
five tabs of Plotly charts that all respond to the filters.

Usage:
    streamlit run streamlit_app.py
"""
# J-D Laurence

import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = Path(__file__).resolve().parent / "data" / "weather.db"

# Plotly's map knows most country names, but not timeanddate's spelling of this one
MAP_NAMES = {"Congo Dem. Rep.": "Democratic Republic of the Congo"}

# Temperature bands in a sensible order (cold to hot) for charts and legends
BAND_ORDER = ["Below 0°C", "0-10°C", "10-20°C", "20-30°C", "Above 30°C"]

st.set_page_config(page_title="World Weather Dashboard", page_icon="🌦️", layout="wide")


# ---------------------------------------------------------------- loading the data
@st.cache_data
def load_observations():
    """Every stored report, joined to its city. Cached so it only runs once."""
    sql = """
        SELECT c.city, c.country, o.sky, o.feel, o.condition, o.is_precipitating,
               o.temperature_c, o.feels_like_c, o.forecast_high_c, o.forecast_low_c,
               o.dew_point_c, o.temp_band, o.humidity_pct, o.visibility_km, o.wind_kmh,
               o.local_hour, o.is_daytime, o.latest_report, o.scraped_at_utc
        FROM observations o
        JOIN cities c ON o.city_id = c.city_id
    """
    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query(sql, conn)

    df["latest_report"] = pd.to_datetime(df["latest_report"])
    df["scraped_at_utc"] = pd.to_datetime(df["scraped_at_utc"], utc=True)
    # One label per scraper run, e.g. "2026-12-14 16:00 UTC", to pick snapshots by
    df["snapshot"] = df["scraped_at_utc"].dt.floor("h").dt.strftime("%Y-%m-%d %H:00 UTC")
    df[["is_precipitating", "is_daytime"]] = df[["is_precipitating", "is_daytime"]].astype(bool)
    df["temp_band"] = pd.Categorical(df["temp_band"], categories=BAND_ORDER, ordered=True)
    return df


@st.cache_data
def load_country_summary():
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query("SELECT * FROM country_summary", conn)


def to_display_units(df, unit):
    """Return a copy with temperature columns converted to the chosen unit."""
    out = df.copy()
    if unit == "°F":
        for col in ["temperature_c", "feels_like_c", "forecast_high_c",
                    "forecast_low_c", "dew_point_c"]:
            out[col] = (out[col] * 9 / 5 + 32).round(1)
    return out


if not DB_PATH.exists():
    st.error("data/weather.db not found. Run scrape_weather.py, clean_weather.py and "
             "load_weather_db.py first.")
    st.stop()

obs = load_observations()
snapshots = sorted(obs["snapshot"].unique(), reverse=True)

# ---------------------------------------------------------------- sidebar filters
st.sidebar.header("Filters")
st.sidebar.caption("Every chart and number on the page updates when you change these.")

snapshot_choice = st.sidebar.selectbox(
    "Snapshot",
    ["Latest report for each city"] + snapshots,
    help="Each run of the scraper adds a snapshot. Pick one, or use each city's newest report.",
)
unit = st.sidebar.radio("Temperature unit", ["°C", "°F"], horizontal=True)

all_countries = sorted(obs["country"].unique())
countries = st.sidebar.multiselect("Countries (leave empty for all)", all_countries)

# Choose the rows for the snapshot first, then apply the other filters
if snapshot_choice == "Latest report for each city":
    current = (obs.sort_values("latest_report")
                  .groupby(["city", "country"], as_index=False)
                  .tail(1))
else:
    current = obs[obs["snapshot"] == snapshot_choice]
current = to_display_units(current, unit)

# Round outwards to whole degrees so the slider's ends include every city
low = float(current["temperature_c"].min() // 1)
high = float(-(-current["temperature_c"].max() // 1))
temp_range = st.sidebar.slider(f"Temperature range ({unit})", low, high, (low, high), step=0.5)

sky_types = sorted(current["sky"].dropna().unique())
skies = st.sidebar.multiselect("Sky conditions (leave empty for all)", sky_types)
precip_only = st.sidebar.checkbox("Only cities with rain or snow right now")
time_of_day = st.sidebar.radio("Local time of day", ["Any", "Daytime", "Night"], horizontal=True)

# A boolean "mask" built up one filter at a time, then applied once
mask = current["temperature_c"].between(*temp_range)
if countries:
    mask &= current["country"].isin(countries)
if skies:
    mask &= current["sky"].isin(skies)
if precip_only:
    mask &= current["is_precipitating"]
if time_of_day != "Any":
    mask &= current["is_daytime"] == (time_of_day == "Daytime")
view = current[mask]

st.sidebar.divider()
st.sidebar.caption(f"Data scraped from timeanddate.com · {obs['city'].nunique()} cities · "
                   f"{len(snapshots)} snapshots · {len(obs)} reports in the database")

# ---------------------------------------------------------------- header + key numbers
st.title("🌦️ World Weather Dashboard")
st.markdown(
    "Current weather for about 140 world cities, scraped from timeanddate.com with "
    "Selenium, cleaned with pandas and stored in SQLite. Use the **filters on the left** "
    "to narrow the cities down, then explore the tabs below. Hover over any chart for "
    "details; drag to zoom, double-click to reset."
)

if view.empty:
    st.warning("No cities match these filters. Try widening the temperature range or "
               "clearing some selections.")
    st.stop()

warmest = view.loc[view["temperature_c"].idxmax()]
coldest = view.loc[view["temperature_c"].idxmin()]

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Cities shown", f"{len(view)}")
m2.metric("Average temperature", f"{view['temperature_c'].mean():.1f}{unit}")
m3.metric(f"Warmest: {warmest['city']}", f"{warmest['temperature_c']:.0f}{unit}")
m4.metric(f"Coldest: {coldest['city']}", f"{coldest['temperature_c']:.0f}{unit}")
m5.metric("Rain or snow", f"{view['is_precipitating'].mean():.0%}")

tab_map, tab_rank, tab_cond, tab_change, tab_data = st.tabs(
    ["🗺️ World map", "🏆 Rankings", "☁️ Conditions", "📈 Change over time", "📋 Data"]
)

# ---------------------------------------------------------------- tab 1: map
with tab_map:
    st.subheader("Average temperature by country")
    st.caption("Countries are shaded by the average temperature of their cities in the "
               "current selection. Grey countries have no cities in the data.")
    by_country = (view.groupby("country", as_index=False)
                      .agg(avg_temp=("temperature_c", "mean"),
                           cities=("city", "count"),
                           city_list=("city", lambda s: ", ".join(sorted(s)))))
    by_country["map_name"] = by_country["country"].replace(MAP_NAMES)
    by_country["avg_temp"] = by_country["avg_temp"].round(1)

    fig = px.choropleth(
        by_country, locations="map_name", locationmode="country names",
        color="avg_temp", color_continuous_scale="RdYlBu_r",
        hover_name="country",
        hover_data={"map_name": False, "avg_temp": True, "cities": True, "city_list": True},
        labels={"avg_temp": f"Avg temp ({unit})", "cities": "Cities", "city_list": "Which"},
    )
    fig.update_geos(showcountries=True, countrycolor="#999", showcoastlines=False,
                    projection_type="natural earth")
    fig.update_layout(height=520, margin=dict(l=0, r=0, t=10, b=0))
    st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- tab 2: rankings
with tab_rank:
    st.subheader("Warmest and coldest cities")
    c1, c2, c3 = st.columns([1, 1, 2])
    which = c1.radio("Show", ["Warmest", "Coldest"], horizontal=True)
    measure = c2.radio("Measure", ["Actual", "Feels like"], horizontal=True)
    if len(view) > 5:
        top_n = c3.slider("Number of cities", 5, min(30, len(view)), min(15, len(view)))
    else:
        top_n = len(view)  # too few cities to need a slider

    col = "temperature_c" if measure == "Actual" else "feels_like_c"
    ranked = view.dropna(subset=[col]).sort_values(col, ascending=(which == "Coldest")).head(top_n)
    ranked = ranked.assign(label=ranked["city"] + ", " + ranked["country"])

    fig = px.bar(
        ranked, x=col, y="label", orientation="h", color=col,
        color_continuous_scale="RdYlBu_r", text=col,
        # Fix the colour scale to the whole selection, so 28° isn't drawn "blue"
        range_color=(view[col].min(), view[col].max()),
        hover_data={"sky": True, "humidity_pct": True, "wind_kmh": True, "label": False},
        labels={col: f"{measure} temperature ({unit})", "label": "",
                "sky": "Sky", "humidity_pct": "Humidity %", "wind_kmh": "Wind km/h"},
    )
    # Largest bar at the top for "Warmest", coldest at the top for "Coldest"
    fig.update_yaxes(categoryorder="array", categoryarray=ranked["label"].tolist()[::-1])
    fig.update_traces(texttemplate="%{text:.0f}°", textposition="outside")
    fig.update_layout(height=max(350, 28 * len(ranked)), coloraxis_showscale=False,
                      margin=dict(t=10))
    st.plotly_chart(fig, width="stretch")

    st.subheader("Countries with two or more cities")
    st.caption("From the database's country_summary view (each city's latest report, "
               "always in °C), sorted warmest first.")
    summary = load_country_summary().sort_values("avg_temp_c", ascending=False)
    if countries:
        summary = summary[summary["country"].isin(countries)]
    st.dataframe(summary, hide_index=True, width="stretch")

# ---------------------------------------------------------------- tab 3: conditions
with tab_cond:
    left, right = st.columns(2)

    with left:
        st.subheader("Temperature vs humidity")
        colour_by = st.selectbox("Colour points by", ["Temperature band", "Sky", "Day or night"])
        colour_col = {"Sky": "sky", "Temperature band": "temp_band",
                      "Day or night": "is_daytime"}[colour_by]
        plot_df = view.assign(is_daytime=view["is_daytime"].map({True: "Day", False: "Night"}))
        fig = px.scatter(
            plot_df, x="temperature_c", y="humidity_pct", color=colour_col,
            size=plot_df["wind_kmh"].fillna(0) + 3, size_max=18,
            hover_name="city",
            hover_data={"country": True, "sky": True, "wind_kmh": True},
            category_orders={"temp_band": BAND_ORDER},
            labels={"temperature_c": f"Temperature ({unit})", "humidity_pct": "Humidity (%)",
                    "sky": "Sky", "temp_band": "Band", "is_daytime": "Time",
                    "wind_kmh": "Wind km/h", "country": "Country"},
        )
        fig.update_layout(height=450, margin=dict(t=10))
        st.plotly_chart(fig, width="stretch")
        st.caption("Bigger dots mean stronger wind.")

    with right:
        st.subheader("How many cities have each sky?")
        sky_counts = view["sky"].value_counts().rename_axis("sky").reset_index(name="cities")
        fig = px.bar(sky_counts, x="cities", y="sky", orientation="h",
                     labels={"cities": "Cities", "sky": ""})
        fig.update_yaxes(categoryorder="total ascending")
        fig.update_layout(height=450, margin=dict(t=10))
        st.plotly_chart(fig, width="stretch")

    st.subheader("Spread of temperatures")
    bins = st.slider("Number of bins", 5, 40, 20)
    fig = px.histogram(
        plot_df, x="temperature_c", color="is_daytime", nbins=bins, barmode="stack",
        labels={"temperature_c": f"Temperature ({unit})", "is_daytime": "Local time"},
    )
    fig.update_layout(height=350, yaxis_title="Cities", margin=dict(t=10))
    st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- tab 4: change over time
with tab_change:
    st.subheader("How temperatures changed between scrapes")
    if len(snapshots) < 2:
        st.info("Only one snapshot so far. Run the scraper again later to see changes.")
    else:
        # Use all snapshots for the chosen cities (ignoring the snapshot filter)
        history = to_display_units(obs[obs["city"].isin(view["city"])], unit)
        default = view.nlargest(3, "temperature_c")["city"].tolist() + \
                  view.nsmallest(2, "temperature_c")["city"].tolist()
        chosen = st.multiselect("Cities to compare", sorted(view["city"].unique()),
                                default=list(dict.fromkeys(default)))
        if chosen:
            fig = px.line(
                history[history["city"].isin(chosen)].sort_values("latest_report"),
                x="latest_report", y="temperature_c", color="city", markers=True,
                hover_data={"sky": True, "country": True},
                labels={"latest_report": "Time of report (city's local time)",
                        "temperature_c": f"Temperature ({unit})", "city": "City"},
            )
            fig.update_layout(height=420, margin=dict(t=10))
            st.plotly_chart(fig, width="stretch")

        # Biggest change between each city's first and last report
        first_last = (history.sort_values("latest_report")
                             .groupby("city")["temperature_c"]
                             .agg(["first", "last", "count"]))
        first_last = first_last[first_last["count"] > 1]
        first_last["change"] = (first_last["last"] - first_last["first"]).round(1)
        biggest = first_last.reindex(first_last["change"].abs()
                                     .sort_values(ascending=False).index).head(15)
        st.subheader("Biggest swings (first report to latest)")
        fig = px.bar(biggest.reset_index(), x="change", y="city", orientation="h",
                     color="change", color_continuous_scale="RdBu_r",
                     color_continuous_midpoint=0,
                     labels={"change": f"Change ({unit})", "city": ""})
        fig.update_yaxes(categoryorder="array",
                         categoryarray=biggest.index.tolist()[::-1])
        fig.update_layout(height=450, coloraxis_showscale=False, margin=dict(t=10))
        st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- tab 5: data table
with tab_data:
    st.subheader("Filtered data")
    show_cols = ["city", "country", "sky", "feel", "temperature_c", "feels_like_c",
                 "humidity_pct", "wind_kmh", "visibility_km", "latest_report"]
    table = view[show_cols].sort_values(["country", "city"]).rename(columns={
        "temperature_c": f"temp {unit}", "feels_like_c": f"feels like {unit}",
        "humidity_pct": "humidity %", "wind_kmh": "wind km/h",
        "visibility_km": "visibility km", "latest_report": "report time (local)",
    })
    st.dataframe(table, hide_index=True, width="stretch")
    st.download_button("Download as CSV", table.to_csv(index=False).encode("utf-8"),
                       file_name="weather_filtered.csv", mime="text/csv")

    with st.expander("About this data"):
        st.markdown(
            "- **Source:** timeanddate.com/weather, scraped with `scrape_weather.py`.\n"
            "- **Report time** is the city's local time of the weather station's latest "
            "report, so cities are not all measured at the same moment.\n"
            "- Each scraper run adds a new snapshot; the database never stores the same "
            "report twice.\n"
            "- Some fields (feels-like, visibility) are missing for a few stations."
        )
