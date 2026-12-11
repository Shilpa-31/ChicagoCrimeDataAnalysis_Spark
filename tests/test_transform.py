import pytest
from pyspark.sql import SparkSession

from spark_jobs import transform

# Unit tests for the Spark cleaning and feature logic.
@pytest.fixture(scope="session")
def spark():
    session = (
        SparkSession.builder.master("local[1]").appName("tests")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
        .getOrCreate()
    )
    yield session
    session.stop()


def raw_row(**overrides):
    row = {field: None for field in transform.RAW_FIELDS}
    row.update(
        id="1", date="2024-03-04T14:30:00.000", primary_type=" theft ",
        location_description="street", arrest="true", domestic="false", district="011",
        latitude="41.88", longitude="-87.63", updated_on="2024-03-10T00:00:00.000",
    )
    row.update(overrides)
    return row


def to_df(spark, *rows):
    return spark.createDataFrame([tuple(r[f] for f in transform.RAW_FIELDS) for r in rows],
                                 transform.RAW_SCHEMA)


def test_types_are_cast_and_text_normalised(spark):
    row = transform.clean_crimes(to_df(spark, raw_row())).first()
    assert row.id == 1
    assert row.primary_type == "THEFT"
    assert row.location_description == "STREET"
    assert row.arrest is True and row.domestic is False
    assert row.district == 11
    assert row.crime_ts.hour == 14


def test_rows_without_required_fields_are_dropped(spark):
    df = to_df(spark, raw_row(id="1"), raw_row(id=None), raw_row(id="3", date="not a date"),
               raw_row(id="4", primary_type=""))
    assert [r.id for r in transform.clean_crimes(df).collect()] == [1]


def test_coordinates_outside_chicago_are_nulled_not_dropped(spark):
    row = transform.clean_crimes(to_df(spark, raw_row(latitude="36.6", longitude="-91.6"))).first()
    assert row.latitude is None and row.longitude is None


def test_duplicates_keep_latest_update(spark):
    df = to_df(spark,
               raw_row(primary_type="THEFT", updated_on="2024-03-05T00:00:00.000"),
               raw_row(primary_type="ROBBERY", updated_on="2024-04-01T00:00:00.000"))
    rows = transform.clean_crimes(df).collect()
    assert len(rows) == 1 and rows[0].primary_type == "ROBBERY"


def test_missing_location_becomes_unknown(spark):
    row = transform.clean_crimes(to_df(spark, raw_row(location_description=None))).first()
    assert row.location_description == "UNKNOWN"


def test_features(spark):
    # 2024-03-04 is a Monday; 2024-03-10 is a Sunday
    df = to_df(spark, raw_row(id="1"), raw_row(id="2", date="2024-03-10T02:00:00.000"))
    rows = {r.id: r for r in transform.process(df).collect()}
    assert rows[1].day_of_week == 1 and rows[1].day_name == "Monday" and rows[1].hour == 14
    assert rows[2].day_of_week == 7 and rows[2].day_name == "Sunday" and rows[2].hour == 2
    assert rows[1].year == 2024 and rows[1].month_num == 3 and str(rows[1].crime_date) == "2024-03-04"


def test_only_needed_columns_are_kept(spark):
    columns = set(transform.process(to_df(spark, raw_row())).columns)
    assert not columns & {"case_number", "iucr", "fbi_code", "beat", "ward"}
    assert {"region", "community_area_name", "crime_date", "hour"} <= columns


def test_community_area_name_and_region(spark):
    df = to_df(spark, raw_row(id="1", community_area="32"), raw_row(id="2", community_area=None))
    rows = {r.id: r for r in transform.process(df).collect()}
    assert rows[1].community_area_name == "Loop" and rows[1].region == "Central"
    assert rows[2].community_area_name == "Unknown" and rows[2].region == "Unknown"


def test_malformed_numbers_become_null(spark):
    row = transform.clean_crimes(to_df(spark, raw_row(district="abc", latitude="n/a"))).first()
    assert row.district is None and row.latitude is None
