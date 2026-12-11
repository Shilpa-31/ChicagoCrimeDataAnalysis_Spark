from datetime import date

import duckdb
import pandas as pd
import pytest

from dashboard_lib import queries as q
from dashboard_lib.data import complete_months

# Dashboard SQL tested on a tiny in memory table with DuckDB.
@pytest.fixture
def db():
    rows = [  # crime_date, primary_type, region, arrest, domestic, hour
        ("2023-06-10", "THEFT", "Central", True, False, 14),
        ("2023-12-01", "THEFT", "Central", False, False, 2),
        ("2024-06-10", "THEFT", "Central", False, False, 14),
        ("2024-06-11", "THEFT", "West Side", True, True, 20),
        ("2024-06-12", "BATTERY", "Central", True, True, 20),
        ("2024-07-01", "O'HARE TEST", "Far North Side", False, False, 9),
    ]
    df = pd.DataFrame(rows, columns=["crime_date", "primary_type", "region", "arrest", "domestic", "hour"])
    df["crime_date"] = pd.to_datetime(df["crime_date"]).dt.date
    df["year"] = [d.year for d in df["crime_date"]]
    df["month_num"] = [d.month for d in df["crime_date"]]
    conn = duckdb.connect()
    conn.register("crimes", df)
    return lambda sql: conn.execute(sql).df()


def all_filters(**overrides):
    base = dict(years=(2023, 2024), date_range=(date(2023, 1, 1), date(2024, 12, 31)))
    base.update(overrides)
    return q.Filters(**base)


def test_kpis_all(db):
    k = db(q.kpis("crimes", all_filters())).iloc[0]
    assert k.crimes == 6 and k.arrests == 3 and k.domestic == 2


@pytest.mark.parametrize("overrides, expected", [
    (dict(years=(2024, 2024)), 4),
    (dict(months=[6]), 4),
    (dict(date_range=(date(2024, 6, 11), date(2024, 6, 30))), 2),
    (dict(regions=["West Side"]), 1),
    (dict(crime_types=["BATTERY", "O'HARE TEST"]), 2),        # quote in a value is escaped
    (dict(years=(2024, 2024), months=[6], regions=["Central"], crime_types=["THEFT"]), 1),
])
def test_each_filter(db, overrides, expected):
    assert db(q.kpis("crimes", all_filters(**overrides))).iloc[0].crimes == expected


def test_counts_by_type(db):
    out = db(q.counts_by("crimes", all_filters(), "primary_type"))
    assert out.iloc[0].primary_type == "THEFT" and out.iloc[0].crimes == 4


def test_trend_by_month(db):
    out = db(q.trend("crimes", all_filters(years=(2024, 2024)), "month"))
    assert out["crimes"].tolist() == [3, 1]


def test_comparison_same_dates_previous_year(db):
    f = all_filters(years=(2024, 2024), months=[6])
    label, sql, prev_start = q.comparison_counts("crimes", f, last_day=date(2024, 7, 1))
    row = db(sql).iloc[0]
    assert row.current_crimes == 3 and row.previous_crimes == 1
    assert prev_start == date(2023, 1, 1) and "2024 vs 2023" in label


def test_partial_last_month_is_dropped():
    df = pd.DataFrame({"period": pd.to_datetime(["2024-01-01", "2024-02-01"]), "crimes": [10, 4]})
    assert len(complete_months(df, pd.Timestamp("2024-02-10"))) == 1
    assert len(complete_months(df, pd.Timestamp("2024-02-29"))) == 2


def test_days_in_selection():
    f = all_filters(years=(2024, 2024))
    assert q.days_in_selection(f, last_day=date(2024, 12, 31)) == 366          # leap year
    assert q.days_in_selection(f, last_day=date(2024, 3, 31)) == 91            # data ends in March
    assert q.days_in_selection(all_filters(years=(2024, 2024), months=[2]), date(2024, 12, 31)) == 29


def test_leap_day():
    assert q.one_year_earlier(date(2024, 2, 29)) == date(2023, 2, 28)


def test_friendly_hour_labels():
    from dashboard_lib.charts import hour_range, hour_tick

    assert [hour_range(h) for h in (0, 5, 11, 12, 17, 23)] == [
        "12 - 1 AM", "5 - 6 AM", "11 AM 1 12 PM", "12 - 1 PM", "5 - 6 PM", "11 PM - 12 AM"]
    assert hour_tick(0) == "12 AM" and hour_tick(14) == "2 PM"
