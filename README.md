# Chicago Crime Data Analysis with Apache Spark

An end-to-end data pipeline that turns **4.6 million Chicago crime records** into an interactive
crime analytics dashboard. Crime records are ingested from the **Chicago Open Data API**, stored raw
in **AWS S3**, cleaned and enriched with **PySpark**, loaded into **PostgreSQL** and explored in a
**Streamlit** dashboard. A daily schedule keeps everything up to date.

```
 Chicago API ──► S3 raw/crimes/ ──► Spark: clean · de-duplicate · enrich ──► S3 processed/crimes/ (Parquet)
 (2010 → today)  (compressed JSON)                                      └──► PostgreSQL crimes_clean_data ──► Dashboard
```

![Dashboard overview](docs/images/dashboard_overview.png)

**Dataset:** [Crimes - 2001 to Present](https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2)
(Chicago Police Department, updated daily). This project loads every crime since **1 January 2010**.

## Aim

- Build a pipeline that **extracts** a large public dataset reliably, **stores** it in a cloud data
  lake and **processes** it with a distributed engine (Apache Spark).
- Keep the data **up to date automatically**, downloading only what changed each day instead of
  the full history.
- Find crime insights: **what** crimes happen, **when** and **where** they happen, and how often they lead
  to an arrest.

## Why Apache Spark

- **Speed:** splits millions of records into parts and processes them in parallel on every CPU core.
- **Works with S3:** reads the raw files from S3 and writes the cleaned data back to S3 directly.
- **Built-in tools for cleaning:** type conversion, removing duplicates and adding new columns at scale.
- **Ready to grow:** the data grows every day, and the same code can run on a cluster
  (e.g. AWS EMR or Databricks) without being rewritten.

## Key findings

From 4,614,657 cleaned records (1 Jan 2010 - early Dec 2026):

| Finding | Result |
|---|---|
| Most common crime | **Theft**, 22% of all reported crimes |
| Most common location | **Street**, 24% of crimes |
| Arrest rate | **21.0%** of reported crimes led to an arrest |
| Domestic crimes | **18.4%** of all crimes were domestic |
| Hotspot community area | **Austin** (West Side) has the most reported crimes |
| Data quality | Only 0.07% of records have no community area; they count in totals but not in area charts |

## Challenges

| Challenge | How it was solved |
|---|---|
| API timed out (HTTP 503) on deep paging | Download **one month per request**, one file per month |
| Connection dropped mid-download | Retries with increasing waits; resume from the last saved month |
| Full download (4.6M rows) too slow to repeat daily | **Incremental ingestion**: only records changed since the last run |
| Keeping the dashboard fast on 4.6M rows | Indexed the filter columns, removed a slow distinct-count query, sampled the map in one pass, cached results until the next run |

## About the repository

```
├── main.py                       # pipeline start from here (ingest + process)
├── dashboard.py                  # Streamlit dashboard
├── config/
│   ├── settings.py               # all settings, read from .env
│   └── chicago_areas.py          # 77 chicago community areas -> names and regions
├── ingestion/fetch_crimes.py     # step 1: API -> S3 (full load + daily updates)
├── spark_jobs/
│   ├── spark_session.py          # SparkSession with the S3 and PostgreSQL connectors
│   ├── transform.py              # step 2: cleaning, new columns
│   └── writers.py                # Parquet + PostgreSQL writers
├── utils/lake.py                 # read/write the S3 data lake
├── dashboard_lib/                # dashboard SQL queries, database access, charts
├── scripts/                      # daily schedule (run_daily.sh + mac launchd plist)
├── jars/                         # PostgreSQL JDBC driver
└── tests/                        # pytest unit tests
```

**1. Ingest** (`ingestion/fetch_crimes.py`): the first run downloads all crimes since 2010 from the
Chicago API, one month at a time, and saves them to S3. Every later run downloads only the records
that are new or changed since the last run.

**2. Process** (`spark_jobs/transform.py`): Spark reads the raw data from S3 (13 of 22 columns),
fixes data types, removes invalid and duplicate records, and adds date, time, community area and
region columns. The cleaned data is saved to S3 as Parquet and loaded into PostgreSQL for the
dashboard.

**Dashboard:** an interactive analytics dashboard built with Streamlit that turns 4.6 million
records into clear crime insights: KPIs, top crimes, busiest hours, top areas and a street-level
crime map, all updated daily and explorable with filters.

![Crime map](docs/images/dashboard_map.png)

![Time patterns](docs/images/dashboard_time_patterns.png)

## Installation

Requirements: Python 3.10+, **Java 17** (for Spark), PostgreSQL, and an AWS account with an S3 bucket
and an IAM user that can read and write it.

```bash
git clone https://github.com/Shilpa-31/ChicagoCrimeDataAnalysis_Spark.git
cd ChicagoCrimeDataAnalysis_Spark

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env     # then set DATA_LAKE_ROOT (S3 bucket) and the PostgreSQL details
aws configure            # your AWS access key
```

## Running

```bash
unset SPARK_HOME                                          # use the Spark that comes with PySpark
export PYSPARK_SUBMIT_ARGS="--driver-memory 4g pyspark-shell"

python main.py                 # first run: full load since START_DATE; later runs: daily update
streamlit run dashboard.py     # open the dashboard at http://localhost:8501
pytest -q                      # run the tests
```

To re-run only the Spark step on data already in S3: `python main.py --steps process`

**Daily schedule (macOS):**

```bash
chmod +x scripts/run_daily.sh && mkdir -p ~/Library/Logs/ChicagoCrime
cp scripts/com.shilpa.chicagocrime.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.shilpa.chicagocrime.plist
```

The pipeline then runs automatically every day at **10:00 AM**. If the Mac is asleep at that time,
it runs when the Mac wakes up. Logs are saved in `~/Library/Logs/ChicagoCrime/`.

## Future improvement

**Process only what changed.** Ingestion is already incremental, but every day Spark still
re-processes all 4.6 million records and reloads the whole PostgreSQL table (about 30 minutes).
Storing the processed data in a table format that supports updates (such as **Delta Lake** or
**Apache Iceberg**) and merging only the new and changed records, with the same upsert into
PostgreSQL, would cut the daily run to a few minutes and make it practical to refresh several
times a day.