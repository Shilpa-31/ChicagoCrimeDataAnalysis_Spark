from dataclasses import dataclass, field
from datetime import date, timedelta

COUNTS = """COUNT(*) AS crimes,
       SUM(CASE WHEN arrest THEN 1 ELSE 0 END) AS arrests,
       SUM(CASE WHEN domestic THEN 1 ELSE 0 END) AS domestic"""


@dataclass
class Filters:
    years: tuple[int, int]
    date_range: tuple[date, date]
    months: list[int] = field(default_factory=list)       # empty list = all months
    regions: list[str] = field(default_factory=list)      # empty list = all regions
    crime_types: list[str] = field(default_factory=list)  # empty list = all types

    # WHERE clause for these filters; start/end override the date range
    def where(self, *, start: date | None = None, end: date | None = None,
              ignore_years: bool = False) -> str:
        start, end = start or self.date_range[0], end or self.date_range[1]
        conditions = [f"crime_date BETWEEN {_date(start)} AND {_date(end)}"]
        if not ignore_years:
            conditions.append(f"year BETWEEN {int(self.years[0])} AND {int(self.years[1])}")
        if self.months:
            conditions.append(f"month_num IN ({', '.join(str(int(m)) for m in self.months)})")
        if self.regions:
            conditions.append(f"region IN ({', '.join(_text(r) for r in self.regions)})")
        if self.crime_types:
            conditions.append(f"primary_type IN ({', '.join(_text(t) for t in self.crime_types)})")
        return "WHERE " + "\n  AND ".join(conditions)

    # The date window actually selected once years and dates are combined
    def effective_period(self) -> tuple[date, date]:
        start = max(self.date_range[0], date(self.years[0], 1, 1))
        end = min(self.date_range[1], date(self.years[1], 12, 31))
        return start, end


# Quote a text value safely for SQL
def _text(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _date(value: date) -> str:
    return f"DATE '{value.isoformat()}'"


def one_year_earlier(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


# Queries
def filter_options(table: str) -> str:
    return f"""SELECT primary_type, region, MIN(crime_date) AS first_day,
       MAX(crime_date) AS last_day, MIN(year) AS first_year, MAX(year) AS last_year, COUNT(*) AS crimes
FROM {table} GROUP BY primary_type, region"""


def kpis(table: str, f: Filters) -> str:
    return f"""SELECT {COUNTS}
FROM {table} {f.where()}"""


# Calendar days covered by the filters
def days_in_selection(f: Filters, last_day: date) -> int:
    start, end = f.effective_period()
    end = min(end, last_day)
    months = set(f.months) or set(range(1, 13))
    return sum(1 for n in range((end - start).days + 1)
               if (start + timedelta(days=n)).month in months)


# Latest selected year vs the same dates a year earlier: (label, sql, earlier start) or None
def comparison_counts(table: str, f: Filters, last_day: date) -> tuple[str, str, date] | None:
    start, end = f.effective_period()
    end = min(end, last_day)
    start = max(start, date(end.year, 1, 1))     # only the latest year in the window
    if start > end:
        return None
    prev_start, prev_end = one_year_earlier(start), one_year_earlier(end)
    sql = f"""SELECT
  SUM(CASE WHEN crime_date >= {_date(start)} THEN 1 ELSE 0 END) AS current_crimes,
  SUM(CASE WHEN crime_date <= {_date(prev_end)} THEN 1 ELSE 0 END) AS previous_crimes,
  MIN(crime_date) AS first_day
FROM {table}
{f.where(start=prev_start, end=end, ignore_years=True)}
  AND (crime_date >= {_date(start)} OR crime_date <= {_date(prev_end)})"""
    label = f"{start:%-d %b} – {end:%-d %b} {end.year} vs {end.year - 1}"
    return label, sql, prev_start


def trend(table: str, f: Filters, grain: str) -> str:
    period = "crime_date" if grain == "day" else "CAST(date_trunc('month', crime_date) AS DATE)"
    return f"""SELECT {period} AS period, COUNT(*) AS crimes
FROM {table} {f.where()} GROUP BY 1 ORDER BY 1"""


def counts_by(table: str, f: Filters, *columns: str, extra_where: str = "") -> str:
    cols = ", ".join(columns)
    return f"""SELECT {cols}, {COUNTS}
FROM {table} {f.where()} {extra_where}
GROUP BY {cols} ORDER BY crimes DESC"""


# Random sample of about 'limit' crimes (filtering on random() is much faster than ORDER BY random())
def map_points(table: str, f: Filters, limit: int, matching_rows: int) -> str:
    keep = min(1.0, 1.2 * limit / max(matching_rows, 1))   # a little extra, LIMIT trims it
    return f"""SELECT latitude, longitude, primary_type, description, crime_date, block,
       location_description, community_area_name, arrest
FROM {table} {f.where()}
  AND latitude IS NOT NULL AND longitude IS NOT NULL
  AND random() < {keep:.8f}
LIMIT {int(limit)}"""


def date_span_days(f: Filters) -> int:
    start, end = f.effective_period()
    return max((end - start + timedelta(days=1)).days, 0)
