#!/bin/bash
# Daily update: downloads crimes added/changed since the last run into S3, then
# Spark rebuilds the processed data and the PostgreSQL tables the dashboard reads.
# (The very first run does the full download since START_DATE instead.)
# Called every day by macOS launchd (scripts/com.shilpa.chicagocrime.plist),
# but you can also run it by hand:  bash scripts/run_daily.sh
#
# Each run writes a log to ~/Library/Logs/ChicagoCrime/pipeline_YYYY-MM-DD.log
# (kept for 7 days) - nothing is written inside the project folder.

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR" || exit 1

# launchd starts with an almost empty environment, so set everything explicitly.
export JAVA_HOME="/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
unset SPARK_HOME
export PYSPARK_SUBMIT_ARGS="--driver-memory 4g pyspark-shell"

LOG_DIR="$HOME/Library/Logs/ChicagoCrime"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/pipeline_$(date +%Y-%m-%d).log"

# Don't start a second run while the previous one is still going.
LOCK="$LOG_DIR/.pipeline.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
    echo "$(date '+%F %T')  Skipped: a previous run is still in progress." >> "$LOG"
    exit 0
fi
trap 'rmdir "$LOCK"' EXIT

# Just after waking from sleep the Wi-Fi may not be back yet: wait up to 5 minutes for the network.
network_ready() {
    /usr/bin/curl -s --max-time 5 -o /dev/null https://data.cityofchicago.org &&
    /usr/bin/curl -s --max-time 5 -o /dev/null https://s3.amazonaws.com
}

{
    echo "===== Pipeline started $(date '+%F %T') ====="
    TRIES=0
    until network_ready; do
        TRIES=$((TRIES + 1))
        if [ "$TRIES" -ge "${NETWORK_WAIT_TRIES:-30}" ]; then
            echo "No internet connection after waiting - skipping this run (it will run again tomorrow)."
            STATUS=1
            break
        fi
        [ "$TRIES" -eq 1 ] && echo "Waiting for the internet connection..."
        sleep 10
    done
    if [ "${STATUS:-0}" -eq 0 ]; then
        "$PROJECT_DIR/.venv/bin/python" main.py
        STATUS=$?
    fi
    echo "Pipeline ended $(date '+%F %T') with exit code $STATUS"
} >> "$LOG" 2>&1

# Keep the last 7 days of logs.
find "$LOG_DIR" -name "pipeline_*.log" -mtime +7 -delete 2>/dev/null

exit $STATUS