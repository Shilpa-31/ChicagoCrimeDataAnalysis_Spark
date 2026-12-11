"""
Step 1 - Ingestion: Chicago Open Data API  ->  data lake (s3 - raw layer).

First run (full load from start date to today)
    Downloads every crime since START_DATE one calendar month at a time and saves
    each month as a compressed JSON Lines file: raw/crimes/crimes_2010-01.jsonl.gz.
    Small requests keep the public API from timing out (HTTP 503), and if a run
    fails, the next run skips the months already saved and carries on.

then run (daily update - scheduler)
    Downloads only records added or changed since the previous run (the API's
    'updated_on' field) into one file, e.g. raw/crimes/updates_20261130T100000.jsonl.gz.
    Spark later keeps the newest version of each crime, so nothing is double counted.
"""

import gzip
import json
import time
from datetime import date, datetime

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import settings
from utils import lake

STATE_FILE = f"{lake.RAW_CRIMES}/_state.json"   # Spark ignores files starting with "_"


# HTTP session that waits and retries on rate limits and server errors
def _http_session() -> requests.Session:
    retry = Retry(total=8, backoff_factor=3, status_forcelist=[429, 500, 502, 503, 504],
                  respect_retry_after_header=True)
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    if settings.SODA_APP_TOKEN:
        session.headers["X-App-Token"] = settings.SODA_APP_TOKEN
    return session


# Network problems mid-download (connection cut, timeout) that are worth retrying.
TRANSIENT_ERRORS = (requests.exceptions.ChunkedEncodingError, requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout)
ATTEMPTS = 5


# One API request; a connection that drops part-way is retried, waiting longer each time
def fetch_page(session: requests.Session, where: str, order: str, offset: int, limit: int) -> list[dict]:
    params = {"$where": where, "$order": order, "$limit": limit, "$offset": offset}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = session.get(settings.API_URL, params=params, timeout=180)
            response.raise_for_status()
            return response.json()
        except TRANSIENT_ERRORS as error:
            if attempt == ATTEMPTS:
                raise
            wait = 15 * attempt
            print(f"    connection problem ({type(error).__name__}); retrying in {wait}s "
                  f"(attempt {attempt + 1} of {ATTEMPTS})")
            time.sleep(wait)


# Every row matching 'where', page by page (normally just one page)
def fetch_all(session: requests.Session, where: str, order: str, max_rows: int | None = None) -> list[dict]:
    rows: list[dict] = []
    while True:
        limit = settings.PAGE_SIZE if max_rows is None else min(settings.PAGE_SIZE, max_rows - len(rows))
        if limit <= 0:
            return rows
        page = fetch_page(session, where, order, len(rows), limit)
        rows.extend(page)
        if len(page) < limit:
            return rows


# Helpers
# First day of every month from the start month up to the end month
def month_starts(start: date, end: date) -> list[date]:
    months, current = [], start.replace(day=1)
    while current <= end:
        months.append(current)
        current = _next_month(current)
    return months


def _next_month(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


def _ts(day: date) -> str:
    return f"'{day:%Y-%m-%d}T00:00:00'"


def _save(name: str, rows: list[dict]) -> str:
    body = "\n".join(json.dumps(row) for row in rows).encode("utf-8")
    return lake.write_bytes(f"{lake.RAW_CRIMES}/{name}", gzip.compress(body))


def _latest_update(rows: list[dict], current: str | None) -> str | None:
    stamps = [r["updated_on"] for r in rows if r.get("updated_on")] + ([current] if current else [])
    return max(stamps) if stamps else None   # ISO timestamps sort correctly as text


def load_state() -> dict:
    raw = lake.read_bytes(STATE_FILE)
    return json.loads(raw) if raw else {}


def save_state(state: dict) -> None:
    lake.write_bytes(STATE_FILE, json.dumps(state, indent=2).encode("utf-8"))


# Main entry point: bring the raw layer up to date and return the rows downloaded
def ingest_to_lake(max_records: int | None = None, full_refresh: bool = False) -> int:
    session = _http_session()
    state = load_state()

    # Start again from scratch when asked to, after a test run, or if START_DATE changed.
    test_run = max_records is not None
    if full_refresh or test_run or state.get("test_run") or state.get("start_date") != settings.START_DATE:
        if state or lake.list_files(lake.RAW_CRIMES):
            print("  starting a fresh download (raw folder cleared)")
        lake.clear(lake.RAW_CRIMES)
        state = {}

    saved = {name[7:14] for name in lake.list_files(lake.RAW_CRIMES) if name.startswith("crimes_")}
    watermark = state.get("watermark")
    total = 0

    # 1) Full load: every month not saved yet (all of them on the first run).
    months = month_starts(date.fromisoformat(settings.START_DATE), date.today())
    missing = [m for m in months if f"{m:%Y-%m}" not in saved]
    if missing and len(missing) < len(months):
        print(f"  resuming full load: {len(months) - len(missing)} of {len(months)} months already saved")
    for month in missing:
        remaining = None if max_records is None else max_records - total
        if remaining is not None and remaining <= 0:
            break
        where = f"date >= {_ts(month)} AND date < {_ts(_next_month(month))}"
        rows = fetch_all(session, where, order="id", max_rows=remaining)
        _save(f"crimes_{month:%Y-%m}.jsonl.gz", rows)
        total += len(rows)
        state["latest_seen"] = _latest_update(rows, state.get("latest_seen"))
        save_state({**state, "start_date": settings.START_DATE, "test_run": test_run})
        print(f"  {month:%Y-%m}: {len(rows):>7,} rows  (downloaded this run: {total:,})")
        time.sleep(0.3)

    # 2) Daily update: everything added or changed since the previous successful run.
    if watermark and not test_run:
        where = f"updated_on >= '{watermark}' AND date >= {_ts(date.fromisoformat(settings.START_DATE))}"
        rows = fetch_all(session, where, order="updated_on, id")
        if rows:
            _save(f"updates_{datetime.now():%Y%m%dT%H%M%S}.jsonl.gz", rows)
        total += len(rows)
        state["latest_seen"] = _latest_update(rows, state.get("latest_seen"))
        print(f"  updates since {watermark}: {len(rows):,} rows")

    # The next run asks for changes after the newest record we have seen.
    state.update(start_date=settings.START_DATE, test_run=test_run,
                 watermark=state.get("latest_seen") or watermark,
                 last_run=datetime.now().isoformat(timespec="seconds"))
    save_state(state)
    print(f"Ingestion finished: {total:,} rows downloaded.")
    return total
