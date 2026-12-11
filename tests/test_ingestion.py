import gzip
import json
from datetime import date

import pytest

from config import settings
from ingestion import fetch_crimes
from utils import lake

# Ingestion logic, tested against a fake API (no network).

# Fake API: 5 crimes per month; updates return 2 records dated 2099 so they are always newest
@pytest.fixture
def fake_api(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_LAKE_ROOT", str(tmp_path))
    monkeypatch.setattr(settings, "START_DATE", "2026-01-01")
    monkeypatch.setattr(settings, "PAGE_SIZE", 3)
    monkeypatch.setattr(fetch_crimes.time, "sleep", lambda s: None)
    calls = []

    def fake_page(session, where, order, offset, limit):
        calls.append((where, offset, limit))
        if where.startswith("updated_on"):
            rows = [{"id": "1", "updated_on": "2099-01-01T00:00:00.000"},
                    {"id": "999", "updated_on": "2099-01-02T00:00:00.000"}]
        else:
            month = where.split("'")[1][:7]
            rows = [{"id": f"{month}-{i}", "updated_on": f"{month}-15T00:00:00.000"} for i in range(5)]
        return rows[offset:offset + limit]

    monkeypatch.setattr(fetch_crimes, "fetch_page", fake_page)
    return tmp_path, calls


def n_months():
    return len(fetch_crimes.month_starts(date.fromisoformat(settings.START_DATE), date.today()))


def raw_files(root):
    return sorted(p.name for p in (root / "raw/crimes").iterdir())


def test_month_starts():
    assert fetch_crimes.month_starts(date(2024, 11, 15), date(2025, 2, 1)) == [
        date(2024, 11, 1), date(2024, 12, 1), date(2025, 1, 1), date(2025, 2, 1)]


def test_first_run_downloads_every_month_compressed(fake_api):
    root, calls = fake_api
    assert fetch_crimes.ingest_to_lake() == 5 * n_months()
    files = [f for f in raw_files(root) if f.startswith("crimes_")]
    assert len(files) == n_months() and files[0] == "crimes_2026-01.jsonl.gz"
    rows = gzip.decompress((root / "raw/crimes" / files[0]).read_bytes()).decode().splitlines()
    assert json.loads(rows[0])["id"] == "2026-01-0"
    assert not any(w.startswith("updated_on") for w, _, _ in calls)   # no update query yet
    assert fetch_crimes.load_state()["watermark"].startswith("2026-")


def test_second_run_only_fetches_updates(fake_api):
    root, calls = fake_api
    fetch_crimes.ingest_to_lake()
    calls.clear()
    assert fetch_crimes.ingest_to_lake() == 2
    assert all(w.startswith("updated_on >=") for w, _, _ in calls)
    assert len([f for f in raw_files(root) if f.startswith("updates_")]) == 1
    assert fetch_crimes.load_state()["watermark"] == "2099-01-02T00:00:00.000"


def test_interrupted_full_load_resumes(fake_api, monkeypatch):
    root, calls = fake_api
    real = fetch_crimes.fetch_page

    def fail_on_march(session, where, order, offset, limit):
        if "2026-03-01" in where.split("AND")[0]:
            raise RuntimeError("503")
        return real(session, where, order, offset, limit)

    monkeypatch.setattr(fetch_crimes, "fetch_page", fail_on_march)
    with pytest.raises(RuntimeError):
        fetch_crimes.ingest_to_lake()
    monkeypatch.setattr(fetch_crimes, "fetch_page", real)
    calls.clear()
    fetch_crimes.ingest_to_lake()
    fetched = {w.split("'")[1][:7] for w, _, _ in calls}
    assert "2026-01" not in fetched and "2026-03" in fetched        # skipped Jan/Feb, resumed at Mar


def test_test_run_then_full_run_starts_clean(fake_api):
    root, _ = fake_api
    assert fetch_crimes.ingest_to_lake(max_records=7) == 7
    assert fetch_crimes.ingest_to_lake() == 5 * n_months()        # test slice was discarded


def test_changed_start_date_starts_clean(fake_api, monkeypatch):
    root, _ = fake_api
    fetch_crimes.ingest_to_lake()
    monkeypatch.setattr(settings, "START_DATE", "2026-06-01")
    fetch_crimes.ingest_to_lake()
    assert min(f for f in raw_files(root) if f.startswith("crimes_")) == "crimes_2026-06.jsonl.gz"


def test_dropped_connection_is_retried(monkeypatch):
    import requests

    monkeypatch.setattr(fetch_crimes.time, "sleep", lambda s: None)
    calls = {"n": 0}

    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return [{"id": "1"}]

    class FlakySession:
        def get(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] < 3:
                raise requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead")
            return FakeResponse()

    assert fetch_crimes.fetch_page(FlakySession(), "x", "id", 0, 10) == [{"id": "1"}]
    assert calls["n"] == 3


def test_gives_up_after_max_attempts(monkeypatch):
    import requests

    monkeypatch.setattr(fetch_crimes.time, "sleep", lambda s: None)

    class DeadSession:
        def get(self, *args, **kwargs):
            raise requests.exceptions.ConnectionError("down")

    with pytest.raises(requests.exceptions.ConnectionError):
        fetch_crimes.fetch_page(DeadSession(), "x", "id", 0, 10)
