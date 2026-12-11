import glob
import os
import re
import sys

import pyspark
from pyspark.sql import SparkSession

from config import settings
from utils import lake


# hadoop-aws must match the Hadoop version bundled with the installed PySpark
def _hadoop_version() -> str:
    jars = glob.glob(os.path.join(os.path.dirname(pyspark.__file__), "jars", "hadoop-client-api-*.jar"))
    match = re.search(r"hadoop-client-api-([\d.]+)\.jar", jars[0]) if jars else None
    return match.group(1) if match else "3.3.4"


# Give Spark the AWS credentials boto3 finds, in memory only (Spark can't read ~/.aws itself)
def _s3_credential_settings() -> dict:
    import boto3

    creds = boto3.Session(region_name=settings.AWS_REGION).get_credentials()
    if creds is None:
        raise RuntimeError("No AWS credentials found. Run 'aws configure' first (see README).")
    creds = creds.get_frozen_credentials()
    conf = {
        "spark.hadoop.fs.s3a.access.key": creds.access_key,
        "spark.hadoop.fs.s3a.secret.key": creds.secret_key,
    }
    if creds.token:  # temporary credentials (SSO / assumed role)
        conf["spark.hadoop.fs.s3a.session.token"] = creds.token
        conf["spark.hadoop.fs.s3a.aws.credentials.provider"] = \
            "org.apache.hadoop.fs.s3a.TemporaryAWSCredentialsProvider"
    else:
        conf["spark.hadoop.fs.s3a.aws.credentials.provider"] = \
            "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider"
    return conf


def create_spark_session(app_name: str = "ChicagoCrimePipeline") -> SparkSession:
    # Spark workers must use this same Python
    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

    packages, local_jars = [], []
    # Local PostgreSQL driver
    bundled = sorted(glob.glob(str(settings.PROJECT_ROOT / "jars" / "postgresql-*.jar")))
    if bundled:
        local_jars.append(bundled[-1])
    else:
        packages.append(settings.POSTGRES_JDBC_PACKAGE)
    if lake.is_s3():
        packages.append(f"org.apache.hadoop:hadoop-aws:{_hadoop_version()}")

    builder = (
        SparkSession.builder.appName(app_name)
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "16")
        .config("spark.ui.showConsoleProgress", "false")
    )
    if local_jars:
        builder = builder.config("spark.jars", ",".join(local_jars))
    if packages:
        builder = builder.config("spark.jars.packages", ",".join(packages))
    if lake.is_s3():
        builder = builder.config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem") \
                         .config("spark.hadoop.fs.s3a.endpoint.region", settings.AWS_REGION)
        for key, value in _s3_credential_settings().items():
            builder = builder.config(key, value)

    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    return spark