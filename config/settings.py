import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name, default)
    return value.strip() if isinstance(value, str) and value.strip() else default


# Chicago Open Data API
API_URL = _env("CRIME_API_URL", "https://data.cityofchicago.org/resource/ijzp-q8t2.json")
SODA_APP_TOKEN = _env("SODA_APP_TOKEN")             # optional free API token; fewer rate limits
START_DATE = _env("START_DATE", "2010-01-01")
PAGE_SIZE = int(_env("PAGE_SIZE", "50000"))         # rows per API request (max 50,000)

# Data lake AWS (S3)
# Data is stored in S3 - "s3://my-bucket/chicago-crime-data"
DATA_LAKE_ROOT = _env("DATA_LAKE_ROOT", "")
AWS_REGION = _env("AWS_REGION", "eu-west-1")

# PostgreSQL for the dashboard
POSTGRES_HOST = _env("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(_env("POSTGRES_PORT", "5433"))
POSTGRES_DB = _env("POSTGRES_DB", "myDatabase")
POSTGRES_USER = _env("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = _env("POSTGRES_PASSWORD", "")
POSTGRES_JDBC_PACKAGE = "org.postgresql:postgresql:42.7.5"

# PostgreSQL tables
CLEAN_TABLE = "crimes_clean_data"
METADATA_TABLE = "pipeline_metadata"    # one row describing the latest pipeline run


def jdbc_url() -> str:
    return f"jdbc:postgresql://{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"


def jdbc_properties() -> dict:
    return {"user": POSTGRES_USER, "password": POSTGRES_PASSWORD, "driver": "org.postgresql.Driver"}


def sqlalchemy_url():
    from sqlalchemy.engine import URL  # imported lazily: Spark jobs don't need it

    return URL.create(
        "postgresql+psycopg2",
        username=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        database=POSTGRES_DB,
    )
