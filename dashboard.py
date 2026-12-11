import colorsys
import hashlib
import logging
from datetime import date
from html import escape

import pandas as pd
import pydeck as pdk
import streamlit as st

from config import settings
from config.chicago_areas import REGIONS
from dashboard_lib import charts
from dashboard_lib import queries as q
from dashboard_lib.data import Database, add_rates, complete_months

st.set_page_config(page_title="Chicago Crime Analytics", page_icon="🔎", layout="wide")
# Silence Streamlit terminal note about filters setting each others values
logging.getLogger("streamlit.elements.lib.policies").setLevel(logging.ERROR)

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
MAP_SAMPLE = 20_000
AVG_DAYS_PER_MONTH = 365.25 / 12   # so a partly finished month counts as a fraction, not a full month

# Styling: bold tabs, compact KPI and finding cards
# Colours: change ACCENT to recolour the whole dashboard (widgets, charts, map dots)
ACCENT = "#501ac6"
ACCENT_RGB = [int(ACCENT[i:i + 2], 16) for i in (1, 3, 5)]
charts.BLUE = ACCENT
# Hue shift that turns Streamlit's default red (slider track, calendar) into ACCENT
HUE_SHIFT = round(colorsys.rgb_to_hls(*[c / 255 for c in ACCENT_RGB])[0] * 360 - 353) % 360

st.markdown("""
<style>
.block-container {padding-top: 2rem;}

/* --- Accent colour on Streamlit's own widgets --------------------------------------- */
/* selected tab: label and underline */
[data-testid="stTab"][aria-selected="true"], [data-testid="stTab"][aria-selected="true"] p,
[data-testid="stTab"]:hover p {color: ACCENT !important;}
[data-testid="stTabs"] .react-aria-SelectionIndicator,
[data-testid="stTabs"] [data-baseweb="tab-highlight"] {background-color: ACCENT !important;}
/* year slider: handles, their numbers, and the filled part of the track */
[data-testid="stSlider"] div:has(> [data-testid="stSliderThumbValue"]) {background-color: ACCENT !important;}
[data-testid="stSliderThumbValue"], [data-testid="stSliderThumbValue"] p {color: ACCENT !important;}
[data-testid="stSlider"] [role="group"] > div > div:first-child {filter: hue-rotate(HUE_SHIFTdeg) brightness(1.25);}
/* selected filter tags, radio buttons, date picker */
[data-testid="stMultiSelectTagsContainer"] [role="group"] > span,
[data-baseweb="tag"] {background-color: ACCENT !important;}
[data-testid="stRadioOption"]:has(input:checked) > div > div:first-child {
    background-color: ACCENT !important; border-color: ACCENT !important;}
[data-testid="stDateInputCalendar"], [data-baseweb="calendar"] {filter: hue-rotate(HUE_SHIFTdeg) brightness(1.15);}
/* focus outlines and button hover */
[data-baseweb="select"] > div:focus-within, [data-baseweb="input"]:focus-within {border-color: ACCENT !important;}
[data-testid="stSidebar"] button:hover, [data-testid="stSidebar"] button:focus-visible {
    border-color: ACCENT !important; color: ACCENT !important;}
[data-testid="stSidebar"] button:active {background-color: ACCENT !important; color: #fff !important;}

/* --- Layout ----------------------------------------------------------------------------- */
[data-testid="stTabs"] [role="tablist"] {display: flex; width: 100%; gap: 0;
    border-bottom: 1px solid rgba(128,128,128,.3);}
[data-testid="stTabs"] [role="tab"] {flex: 1 1 0; justify-content: center; padding: .55rem 0;}
[data-testid="stTabs"] [role="tab"] p {font-size: 1.05rem !important; font-weight: 700 !important;
    text-align: center; width: 100%;}
.kpi-row, .find-row {display: grid; gap: .75rem; margin: .25rem 0 1rem;}
.kpi-row {grid-template-columns: repeat(5, minmax(0, 1fr));}
.find-row {grid-template-columns: repeat(4, minmax(0, 1fr));}
.card {border: 1px solid rgba(128,128,128,.25); border-radius: .6rem; padding: .7rem .9rem;
       background: rgba(128,128,128,.04);}
.card .label {font-size: .78rem; opacity: .7; text-transform: uppercase; letter-spacing: .03em;}
.card .value {font-size: 1.6rem; font-weight: 700; line-height: 1.3;}
.card .note {font-size: .8rem; opacity: .75;}
.find .value {font-size: 1.1rem;}
.find {border-left: 4px solid ACCENT;}
.up {color: #d03b3b;} .down {color: #0ca30c;}
@media (max-width: 900px) {.kpi-row, .find-row {grid-template-columns: repeat(2, 1fr);}}
</style>
""".replace("ACCENT", ACCENT).replace("HUE_SHIFT", str(HUE_SHIFT)), unsafe_allow_html=True)


# Data access (cached so repeated filter combinations are instant)
@st.cache_resource
def get_db() -> Database:
    return Database()


# Checked every minute, so the dashboard notices when the pipeline has refreshed the data
@st.cache_data(ttl=60, show_spinner=False)
def get_metadata() -> pd.Series:
    return get_db().pipeline_metadata()


@st.cache_data(ttl=24 * 3600, show_spinner="Crunching millions of crimes...", max_entries=150)
def _cached_query(sql: str, data_version: str) -> pd.DataFrame:
    return get_db().query(sql)


# Run a query once per data refresh: results are reused until the pipeline loads new data
def run(sql: str) -> pd.DataFrame:
    return _cached_query(sql, str(get_metadata()["run_at"]))


def card(label: str, value: str, note: str = "", kind: str = "") -> str:
    return (f'<div class="card {kind}"><div class="label">{escape(label)}</div>'
            f'<div class="value">{value}</div><div class="note">{note}</div></div>')


try:
    db = get_db()
    meta = get_metadata()
    options = run(q.filter_options(db.table))
except Exception as error:
    st.error(
        f"Could not read the crime data from PostgreSQL ({settings.jdbc_url()}).\n\n"
        "Check that PostgreSQL is running and your '.env' settings are right, and that the"
        "pipeline has run at least once ('python main.py').\n\n"
        f"Details: `{error}`"
    )
    st.stop()

first_day = pd.Timestamp(options["first_day"].min()).date()
last_day = pd.Timestamp(options["last_day"].max()).date()
years = list(range(int(options["first_year"].min()), int(options["last_year"].max()) + 1))
type_order = options.groupby("primary_type")["crimes"].sum().sort_values(ascending=False).index.tolist()
present_regions = set(options["region"])
region_order = [r for r in REGIONS if r in present_regions] + sorted(present_regions - set(REGIONS))

# Sidebar filters (years and date range keep each other in sync via the callbacks below)
FULL_PERIOD = (first_day, last_day)
DEFAULT_FILTERS = {"f_years": (years[0], years[-1]), "f_months": [], "f_dates": FULL_PERIOD,
                   "f_regions": [], "f_types": []}


# Moving the year slider sets the date range to those whole years
def _years_changed():
    picked_years = st.session_state.get("f_years")
    if not picked_years:               # slider not on the page yet (e.g. a tab left open across a restart)
        return
    y0, y1 = picked_years
    st.session_state["f_dates"] = (max(first_day, date(y0, 1, 1)), min(last_day, date(y1, 12, 31)))


# Picking dates moves the year slider to the years those dates cover
def _dates_changed():
    picked_dates = st.session_state.get("f_dates") or ()
    if len(picked_dates) == 2:         # ignore the moment between the first and second click
        st.session_state["f_years"] = (picked_dates[0].year, picked_dates[1].year)


def _reset_filters():
    for key, value in DEFAULT_FILTERS.items():
        st.session_state[key] = value


with st.sidebar:
    st.header("Filters")
    if len(years) > 1:
        year_range = st.select_slider("Years", options=years, value=DEFAULT_FILTERS["f_years"],
                                      key="f_years", on_change=_years_changed)
    else:
        year_range = (years[0], years[0])
    months = st.multiselect("Months", MONTH_NAMES, key="f_months", placeholder="All months")
    picked = st.date_input("Date range", value=FULL_PERIOD, min_value=first_day, max_value=last_day,
                           key="f_dates", on_change=_dates_changed, format="DD/MM/YYYY")
    regions = st.multiselect("Region", region_order, key="f_regions", placeholder="All regions",
                             help="The city's nine 'sides', based on community areas.")
    crime_types = st.multiselect("Crime type", type_order, key="f_types",
                                 placeholder="All crime types", format_func=str.title)
    st.button("Reset filters", on_click=_reset_filters, width="stretch")

date_range = (picked[0], picked[1]) if len(picked) == 2 else (picked[0] if picked else first_day, last_day)
filters = q.Filters(
    years=tuple(year_range), date_range=date_range,
    months=[MONTH_NAMES.index(m) + 1 for m in months], regions=regions, crime_types=crime_types,
)
period_start, period_end = filters.effective_period()

# Header
st.title("Chicago Crime Analytics", text_alignment="center")
st.caption(
    f"Reported crimes from {period_start:%d %b %Y} - {min(period_end, last_day):%d %b %Y} · "
    f"Data refreshed {pd.Timestamp(meta['run_at']):%d %b %Y %H:%M} UTC ·", text_alignment="center"
)

k = run(q.kpis(db.table, filters)).iloc[0]
total = int(k["crimes"] or 0)
days = max(q.days_in_selection(filters, last_day), 1)
if total == 0:
    st.info("No crimes match the current filters. Widen the filters or press **Reset filters**.")
    st.stop()

# KPI Cards
comparison_html = card("vs last year", "—", "no earlier year to compare")
comparison = q.comparison_counts(db.table, filters, last_day)
if comparison:
    label, sql, prev_start = comparison
    c = run(sql).iloc[0]
    if prev_start >= first_day and (c["previous_crimes"] or 0) > 0:
        change = c["current_crimes"] / c["previous_crimes"] - 1
        arrow, cls = ("▲", "up") if change > 0 else ("▼", "down")
        comparison_html = card("vs last year", f'<span class="{cls}">{arrow} {abs(change):.1%}</span>',
                               escape(label))

st.markdown('<div class="kpi-row">' + "".join([
    card("Total crimes", f"{total:,}", f"{days:,} days"),
    (card("Per month", f"{total / (days / AVG_DAYS_PER_MONTH):,.0f}", "average")
     if days >= 28 else card("Per day", f"{total / days:,.0f}", "average")),
    card("Arrest rate", f"{k['arrests'] / total:.1%}", f"{int(k['arrests']):,} arrests"),
    card("Domestic", f"{k['domestic'] / total:.1%}", f"{int(k['domestic']):,} cases"),
    comparison_html,
]) + "</div>", unsafe_allow_html=True)

# Queries shared by the findings and the tabs
by_type = add_rates(run(q.counts_by(db.table, filters, "primary_type")))
hour_weekday = run(q.counts_by(db.table, filters, "day_of_week", "day_name", "hour"))
by_area = add_rates(run(q.counts_by(db.table, filters, "community_area_name", "region",
                                    extra_where="AND community_area_name <> 'Unknown'")))
by_location = add_rates(run(q.counts_by(db.table, filters, "location_description")))

# Key findings
top_type = by_type.iloc[0]
by_hour = hour_weekday.groupby("hour")["crimes"].sum()
top_location = by_location.iloc[0]
findings = [
    card("Most common crime", escape(top_type["primary_type"].title()),
         f"{top_type['crimes'] / total:.0%} of all crimes", "find"),
    card("Peak hour", charts.hour_range(int(by_hour.idxmax())),
         f"Quiet hour: {charts.hour_range(int(by_hour.idxmin()))}", "find"),
]
if not by_area.empty:
    top_area = by_area.iloc[0]
    findings.append(card("Hotspot area", escape(top_area["community_area_name"]),
                         f"{escape(top_area['region'])} · {int(top_area['crimes']):,} crimes", "find"))
findings.append(card("Top location", escape(top_location["location_description"].title()),
                     f"{top_location['crimes'] / total:.0%} of crimes", "find"))
st.markdown("#### Key findings")
st.markdown('<div class="find-row">' + "".join(findings) + "</div>", unsafe_allow_html=True)

# Tabs
tab_overview, tab_types, tab_time, tab_map, tab_areas, tab_data = st.tabs(
    ["Overview", "Crime Types", "Time Patterns", "Crime Map", "Areas", "Data"])

with tab_overview:
    grain = "day" if q.date_span_days(filters) <= 120 else "month"
    trend = run(q.trend(db.table, filters, grain))
    if grain == "month":
        trend = complete_months(trend, pd.Timestamp(last_day))
    st.subheader("Crimes per day" if grain == "day" else "Crimes per month", text_alignment="center")
    st.plotly_chart(charts.trend_line(trend, grain), width="stretch", key="chart_trend")
    if grain == "month":
        st.caption("NOTE: An incomplete latest month is dropped so it doesn't look like a sudden drop in crime.")

    st.subheader("Crimes per year", text_alignment="center")
    by_year = run(q.counts_by(db.table, filters, "year"))
    unfinished = last_day.year if last_day < date(last_day.year, 12, 31) else None
    st.plotly_chart(charts.yearly_columns(by_year, unfinished, f"(data up to {last_day:%d %b})"),
                    width="stretch", key="chart_years")
    if unfinished in by_year["year"].astype(int).values:
        st.caption(f"NOTE: {unfinished} is still in progress (data up to {last_day:%d %B}), "
                   "so its bar is lighter.")

    st.subheader("Crimes by region", text_alignment="center")
    by_region = run(q.counts_by(db.table, filters, "region", extra_where="AND region <> 'Unknown'"))
    if by_region.empty:
        st.info("No crimes with a known region match these filters.")
    else:
        st.plotly_chart(charts.horizontal_bar(by_region, "region", "crimes"), width="stretch", key="chart_regions")

with tab_types:
    n_types = len(by_type)
    top_n = st.slider("Show top", 1, n_types, min(12, n_types), key="top_types") if n_types > 1 else 1
    top = by_type.head(top_n).copy()
    top["primary_type"] = top["primary_type"].str.title()
    left, right = st.columns(2)
    with left:
        st.subheader("Most reported crimes", text_alignment="center")
        st.plotly_chart(charts.horizontal_bar(top, "primary_type", "crimes"), width="stretch", key="chart_types")
    with right:
        st.subheader("Arrest rate by crime type", text_alignment="center")
        st.plotly_chart(charts.horizontal_bar(top, "primary_type", "arrest_rate", value_format=".0%",
                                              hover_name="arrested"), width="stretch", key="chart_arrest_rate")

with tab_time:
    st.subheader("When do crimes happen?", text_alignment="center")
    st.plotly_chart(charts.weekday_hour_heatmap(hour_weekday), width="stretch", key="chart_heatmap")
    st.subheader("Crimes by hour of day", text_alignment="center")
    st.plotly_chart(charts.hourly_bar(hour_weekday), width="stretch", key="chart_hourly")

with tab_map:
    # st.subheader("Where crimes happen")
    map_sql = q.map_points(db.table, filters, MAP_SAMPLE, total)
    points = run(map_sql)
    if points.empty:
        st.info("No geolocated crimes for the current filters.")
    else:
        points = points.assign(
            crime_type=points["primary_type"].str.title(),
            detail=points["description"].fillna("").str.title(),
            when=pd.to_datetime(points["crime_date"]).dt.strftime("%d %b %Y"),
            arrested=points["arrest"].map({True: "Yes", False: "No"}),
            place=points["location_description"].str.title(),
        )[["latitude", "longitude", "crime_type", "detail", "when", "block", "place",
           "community_area_name", "arrested"]]
        layer = pdk.Layer("ScatterplotLayer", data=points, get_position=["longitude", "latitude"],
                          get_radius=35, radius_min_pixels=2, get_fill_color=ACCENT_RGB + [170],
                          get_line_color=[255, 255, 255], line_width_min_pixels=0.5, stroked=True,
                          pickable=True)
        tooltip = {"html": "<b>{crime_type}</b> · {detail}<br/>{when}<br/>{block}<br/>"
                           "{place} · {community_area_name}<br/>Arrest: {arrested}"}
        view = pdk.ViewState(latitude=float(points["latitude"].median()),
                             longitude=float(points["longitude"].median()), zoom=10.3, pitch=0)
        # A new container key for every filter combination makes the browser draw a fresh map
        with st.container(key=f"map_{hashlib.md5(map_sql.encode()).hexdigest()[:12]}"):
            st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, tooltip=tooltip,
                                     map_provider="carto", map_style="road"), height=620)
        named = [r for r in regions if r != "Unknown"]
        if named:
            area = "in " + ", ".join(named) + (" regions" if len(named) > 1 else " region")
            if "Unknown" in regions:
                area += " or with no community area recorded"
        elif regions:                      # only when region "Unknown" is selected
            area = "with no community area recorded"
        else:
            area = "in all of Chicago"
        shown = (f"a random sample of {len(points):,} of the {total:,}" if len(points) >= MAP_SAMPLE
                 else f"all {len(points):,} mapped")
        st.caption(f"Showing {shown} crimes {area}. Zoom and drag to explore; hover for details.")

with tab_areas:
    left, right = st.columns(2)
    with left:
        st.subheader("Top community areas")
        top_areas = by_area.head(15).copy()
        top_areas["label"] = top_areas["community_area_name"] + " (" + top_areas["region"] + ")"
        if top_areas.empty:
            st.info("No crimes with a known community area match these filters.")
        else:
            st.plotly_chart(charts.horizontal_bar(top_areas, "label", "crimes"), width="stretch", key="chart_areas")
    with right:
        st.subheader("Top police districts")
        districts = run(q.counts_by(db.table, filters, "district", extra_where="AND district IS NOT NULL"))
        districts = districts.head(10).assign(district=lambda d: "District " + d["district"].astype(int).astype(str))
        st.plotly_chart(charts.horizontal_bar(districts, "district", "crimes"), width="stretch", key="chart_districts")
    st.subheader("Top location types")
    locations = by_location.head(10).copy()
    locations["location_description"] = locations["location_description"].str.title()
    st.plotly_chart(charts.horizontal_bar(locations, "location_description", "crimes"), width="stretch", key="chart_locations")

with tab_data:
    choice = st.radio("Table", ["Crime types", "Community areas", "Location types"], horizontal=True,
                      label_visibility="collapsed")
    table, first_col = {
        "Crime types": (by_type, "primary_type"),
        "Community areas": (by_area, "community_area_name"),
        "Location types": (by_location, "location_description"),
    }[choice]
    cols = [first_col] + (["region"] if choice == "Community areas" else []) + \
           ["crimes", "arrests", "arrest_rate", "domestic_rate"]
    st.dataframe(
        table[cols], hide_index=True, width="stretch", height=520,
        column_config={
            first_col: choice[:-1],
            "region": "Region",
            "crimes": st.column_config.NumberColumn("Crimes", format="localized"),
            "arrests": st.column_config.NumberColumn("Arrests", format="localized"),
            "arrest_rate": st.column_config.NumberColumn("Arrest rate", format="percent"),
            "domestic_rate": st.column_config.NumberColumn("Domestic", format="percent"),
        },
    )
    st.download_button(f"Download {choice.lower()} (CSV)", table[cols].to_csv(index=False),
                       f"chicago_{choice.lower().replace(' ', '_')}.csv", "text/csv")
