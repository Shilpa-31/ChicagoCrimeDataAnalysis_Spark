from pyspark.sql import DataFrame

from config import settings

# Writes DataFrames to the data lake (Parquet) and to PostgreSQL.

# Overwrite 'path' with one folder per partition value, e.g. .../year=2024/month_num=3/
def write_parquet(df: DataFrame, path: str, partition_by: list[str]) -> None:
    df.write.mode("overwrite").partitionBy(*partition_by).parquet(path)


# Load a staging table, then swap it in at once so the dashboard never sees a half-loaded table
def replace_postgres_table(df: DataFrame, table: str, index_columns: list[str] = ()) -> None:
    from sqlalchemy import create_engine, text

    staging = f"{table}_staging"
    (df.write.mode("overwrite")
       .option("batchsize", 20_000)
       .option("numPartitions", 8)          # 8 parallel connections for the insert
       .jdbc(settings.jdbc_url(), staging, properties=settings.jdbc_properties()))

    engine = create_engine(settings.sqlalchemy_url())
    with engine.begin() as conn:            # all or nothing
        conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        conn.execute(text(f"ALTER TABLE {staging} RENAME TO {table}"))
        for column in index_columns:
            conn.execute(text(f"CREATE INDEX ix_{table}_{column} ON {table} ({column})"))
        conn.execute(text(f"ANALYZE {table}"))
    engine.dispose()
