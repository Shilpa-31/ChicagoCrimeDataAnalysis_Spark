"""
Step 2 - Processing: raw API records  ->  clean, typed, enriched crime table.

'clean_crimes' fixes types and removes unwanted rows; 'add_features' derives the
calendar, time and area fields the dashboard uses. Both are pure DataFrame -> DataFrame functions,
so they are easy to unit test (see tests/test_transform.py).
"""

from datetime import datetime, timezone
from itertools import chain

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from config.chicago_areas import AREA_TO_REGION, COMMUNITY_AREAS

# Only using 13 cloumns out of 22
RAW_FIELDS = [
    "id", "date", "block", "primary_type", "description", "location_description",
    "arrest", "domestic", "district", "community_area", "latitude", "longitude", "updated_on",
]
RAW_SCHEMA = StructType([StructField(name, StringType()) for name in RAW_FIELDS])

# Chicago local time without a zone, e.g. 2024-03-01T14:30:00.000
API_TIMESTAMP = "yyyy-MM-dd'T'HH:mm:ss.SSS"

# Rough bounding box around Chicago - coordinates outside it are data errors.
LAT_RANGE = (41.60, 42.05)
LON_RANGE = (-87.95, -87.50)

# Trim, upper-case, and turn empty strings into null
def _clean_text(column: str):
    value = F.upper(F.trim(F.col(column)))
    return F.when(value == "", None).otherwise(value)

# Text to number
def _number(column: str, sql_type: str):
    return F.expr(f"try_cast({column} AS {sql_type})")


def _timestamp(column: str):
    return F.try_to_timestamp(F.col(column), F.lit(API_TIMESTAMP))


def _to_bool(column: str):
    return F.lower(F.trim(F.col(column))).isin("true", "t", "1", "y", "yes")


def clean_crimes(raw: DataFrame) -> DataFrame:
    df = raw.select(
        _number("id", "bigint").alias("id"),
        _timestamp("date").alias("crime_ts"),
        _clean_text("block").alias("block"),
        _clean_text("primary_type").alias("primary_type"),
        _clean_text("description").alias("description"),
        F.coalesce(_clean_text("location_description"), F.lit("UNKNOWN")).alias("location_description"),
        _to_bool("arrest").alias("arrest"),
        _to_bool("domestic").alias("domestic"),
        _number("district", "int").alias("district"),
        _number("community_area", "int").alias("community_area"),
        _number("latitude", "double").alias("latitude"),
        _number("longitude", "double").alias("longitude"),
        _timestamp("updated_on").alias("updated_on"),
    )

    # A record is unusable without an id, a timestamp and a crime type.
    df = df.dropna(subset=["id", "crime_ts", "primary_type"])

    # Keep the record but blank out coordinates that fall outside Chicago.
    inside_city = (
        F.col("latitude").between(*LAT_RANGE) & F.col("longitude").between(*LON_RANGE)
    )
    df = df.withColumn("latitude", F.when(inside_city, F.col("latitude"))) \
           .withColumn("longitude", F.when(inside_city, F.col("longitude")))

    # The same crime can appear twice, keep its most recently updated version.
    latest_first = Window.partitionBy("id").orderBy(F.col("updated_on").desc_nulls_last())
    df = df.withColumn("_rank", F.row_number().over(latest_first)) \
           .filter(F.col("_rank") == 1).drop("_rank")
    return df


# Spark map literal, e.g. {1: "Rogers Park", ...}, to look values up by key
def _lookup(mapping: dict):
    return F.create_map(*[F.lit(x) for x in chain(*mapping.items())])


# Derive the calendar, time and area fields the dashboard filters and groups by
def add_features(df: DataFrame) -> DataFrame:
    area = F.col("community_area")
    return (
        df.withColumn("community_area_name", F.coalesce(_lookup(COMMUNITY_AREAS)[area], F.lit("Unknown")))
        .withColumn("region", F.coalesce(_lookup(AREA_TO_REGION)[area], F.lit("Unknown")))
        .withColumn("crime_date", F.to_date("crime_ts"))
        .withColumn("year", F.year("crime_ts"))
        .withColumn("month_num", F.month("crime_ts"))           # 1-12
        .withColumn("hour", F.hour("crime_ts"))
        # Spark: Sunday=1 ... Saturday=7  ->  ISO: Monday=1 ... Sunday=7
        .withColumn("day_of_week", ((F.dayofweek("crime_ts") + 5) % 7) + 1)
        .withColumn("day_name", F.date_format("crime_ts", "EEEE"))
    )


def process(raw: DataFrame) -> DataFrame:
    return add_features(clean_crimes(raw))


# One row describing this run, shown in the dashboard header
def run_summary(spark, clean: DataFrame, raw_rows: int) -> DataFrame:
    stats = clean.agg(F.count("*").alias("clean_rows"), F.min("crime_ts").alias("first_crime"),
                      F.max("crime_ts").alias("last_crime")).first()
    return spark.createDataFrame(
        [(datetime.now(timezone.utc).replace(tzinfo=None), raw_rows, stats["clean_rows"],
          stats["first_crime"], stats["last_crime"])],
        "run_at timestamp, raw_rows long, clean_rows long, first_crime timestamp, last_crime timestamp",
    )
