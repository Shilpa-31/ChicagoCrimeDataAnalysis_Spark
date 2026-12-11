import pandas as pd
from sqlalchemy import create_engine
from config import settings

class Database:

    table = settings.CLEAN_TABLE

    def __init__(self):
        self._engine = create_engine(settings.sqlalchemy_url(), pool_pre_ping=True)

    def query(self, sql: str) -> pd.DataFrame:
        with self._engine.connect() as conn:
            return pd.read_sql_query(sql, conn)

    def pipeline_metadata(self) -> pd.Series:
        return self.query(f"SELECT * FROM {settings.METADATA_TABLE}").iloc[0]

# Drop the latest month
def complete_months(monthly: pd.DataFrame, last_day: pd.Timestamp) -> pd.DataFrame:
    last_day = pd.Timestamp(last_day).normalize()
    if last_day < last_day + pd.offsets.MonthEnd(0):
        return monthly[pd.to_datetime(monthly["period"]) < last_day.to_period("M").to_timestamp()]
    return monthly

# Percentage of arrest rate
def add_rates(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["arrest_rate"] = df["arrests"] / df["crimes"]
    df["domestic_rate"] = df["domestic"] / df["crimes"]
    return df