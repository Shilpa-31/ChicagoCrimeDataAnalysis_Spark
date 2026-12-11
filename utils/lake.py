"""
Tiny helper for reading and writing the data lake in S3. (A local folder also
works, but only the unit tests use that, the pipeline itself requires S3.)

Layout:

    <DATA_LAKE_ROOT>/
    ├── raw/crimes/
    │   ├── crimes_2010-01.jsonl.gz ...     one file per month (initial full load)
    │   ├── updates_20261130T1000.jsonl.gz  records added/changed since the previous run
    │   └── _state.json                     what has been downloaded so far
    └── processed/crimes/year=YYYY/month_num=M/   cleaned Parquet written by Spark
"""

from pathlib import Path

from config import settings

RAW_CRIMES = "raw/crimes"
PROCESSED_CRIMES = "processed/crimes"


def is_s3() -> bool:
    return settings.DATA_LAKE_ROOT.startswith(("s3://", "s3a://"))


def _bucket_and_prefix() -> tuple[str, str]:
    bucket, _, prefix = settings.DATA_LAKE_ROOT.split("://", 1)[1].partition("/")
    return bucket, prefix.strip("/")


def _key(relative: str) -> str:
    _, prefix = _bucket_and_prefix()
    return f"{prefix}/{relative}" if prefix else relative


def _s3():
    import boto3

    return boto3.client("s3", region_name=settings.AWS_REGION)


def local_path(relative: str) -> Path:
    return (settings.PROJECT_ROOT / settings.DATA_LAKE_ROOT / relative).resolve()


# Path Spark reads and writes (S3 is reached through the s3a connector)
def spark_path(relative: str) -> str:
    if is_s3():
        bucket, _ = _bucket_and_prefix()
        return f"s3a://{bucket}/{_key(relative)}"
    return str(local_path(relative))


# Write one file into the lake and return where it went
def write_bytes(relative: str, data: bytes) -> str:
    if is_s3():
        bucket, _ = _bucket_and_prefix()
        _s3().put_object(Bucket=bucket, Key=_key(relative), Body=data)
        return f"s3://{bucket}/{_key(relative)}"
    path = local_path(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


# File contents, or None if the file doesn't exist
def read_bytes(relative: str) -> bytes | None:
    if is_s3():
        bucket, _ = _bucket_and_prefix()
        from botocore.exceptions import ClientError

        try:
            return _s3().get_object(Bucket=bucket, Key=_key(relative))["Body"].read()
        except ClientError as error:
            if error.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return None
            raise
    path = local_path(relative)
    return path.read_bytes() if path.exists() else None


# Names of the files directly inside a lake folder (empty if it doesn't exist)
def list_files(relative: str) -> list[str]:
    if is_s3():
        bucket, _ = _bucket_and_prefix()
        prefix = _key(relative).rstrip("/") + "/"
        names = []
        for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            names += [obj["Key"][len(prefix):] for obj in page.get("Contents", [])]
        return sorted(n for n in names if n and "/" not in n)
    folder = local_path(relative)
    return sorted(p.name for p in folder.iterdir() if p.is_file()) if folder.exists() else []


# Delete everything under a lake folder
def clear(relative: str) -> None:
    if is_s3():
        bucket, _ = _bucket_and_prefix()
        prefix = _key(relative).rstrip("/") + "/"
        s3 = _s3()
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            keys = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
            if keys:
                s3.delete_objects(Bucket=bucket, Delete={"Objects": keys})
    else:
        import shutil

        shutil.rmtree(local_path(relative), ignore_errors=True)
