import argparse
import time

from config import settings
from utils import lake

STEPS = ("ingest", "process")


def run_process() -> None:
    from spark_jobs import transform, writers
    from spark_jobs.spark_session import create_spark_session

    spark = create_spark_session()
    try:
        raw = spark.read.schema(transform.RAW_SCHEMA).json(lake.spark_path(lake.RAW_CRIMES))
        raw_rows = raw.count()
        clean = transform.process(raw).cache()
        print(f"  raw rows: {raw_rows:,}  ->  clean rows (duplicates removed): {clean.count():,}")

        writers.write_parquet(clean, lake.spark_path(lake.PROCESSED_CRIMES), ["year", "month_num"])
        print("  saved processed Parquet to the data lake")

        writers.replace_postgres_table(
            clean, settings.CLEAN_TABLE,
            index_columns=["crime_date", "primary_type", "region", "year", "month_num"])
        writers.replace_postgres_table(transform.run_summary(spark, clean, raw_rows),
                                       settings.METADATA_TABLE)
        print(f"  loaded PostgreSQL tables {settings.CLEAN_TABLE} and {settings.METADATA_TABLE}")
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Chicago crime data pipeline")
    parser.add_argument("--steps", default=",".join(STEPS), help="comma-separated: ingest,process")
    parser.add_argument("--max-records", type=int, default=None,
                        help="download at most this many rows (quick test run)")
    parser.add_argument("--full-refresh", action="store_true",
                        help="delete the raw data and download everything since START_DATE again")
    args = parser.parse_args()

    if not settings.DATA_LAKE_ROOT.startswith("s3://"):
        parser.error("DATA_LAKE_ROOT in .env must be an S3 location, e.g. "
                     "s3://your-bucket/chicago-crime-data (data is never stored in the project folder)")

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    unknown = set(steps) - set(STEPS)
    if unknown:
        parser.error(f"unknown step(s): {', '.join(sorted(unknown))}")

    print(f"Data lake: {settings.DATA_LAKE_ROOT} | Postgres: {settings.jdbc_url()} | "
          f"crimes since {settings.START_DATE}")
    started = time.time()

    if "ingest" in steps:
        from ingestion.fetch_crimes import ingest_to_lake

        print("\n[1/2] Ingesting crime records into s3 bucket...")
        ingest_to_lake(max_records=args.max_records, full_refresh=args.full_refresh)

    if "process" in steps:
        print("\n[2/2] Processing with Spark...")
        run_process()

    print(f"\nPipeline finished in {(time.time() - started) / 60:.1f} min.")


if __name__ == "__main__":
    main()
