import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

NAMESPACE = "MiniEshop/Reviews"
ENV = {
    "AWS_ENDPOINT_URL": os.environ.get("AWS_ENDPOINT_URL", "http://localhost:4567"),
    "AWS_ACCESS_KEY_ID": os.environ.get("AWS_ACCESS_KEY_ID", "test"),
    "AWS_SECRET_ACCESS_KEY": os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    "AWS_DEFAULT_REGION": os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
    "AWS_PAGER": "",
    "MSYS_NO_PATHCONV": "1",
}


def aws_exe():
    found = shutil.which("aws")
    if found:
        return found
    default = r"C:\Program Files\Amazon\AWSCLIV2\aws.exe"
    if os.path.exists(default):
        return default
    raise SystemExit("AWS CLI not found: install it with 'winget install Amazon.AWSCLI'")


def aws(*args):
    result = subprocess.run([aws_exe(), *args, "--output", "json"], capture_output=True, text=True,
                            env={**os.environ, **ENV})
    if result.returncode != 0:
        raise SystemExit(f"aws {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return json.loads(result.stdout or "{}")


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def window(minutes=None, start=None, end=None):
    end_dt = parse_time(end) if end else datetime.now(timezone.utc) + timedelta(seconds=30)
    start_dt = parse_time(start) if start else end_dt - timedelta(minutes=minutes or 5)
    return start_dt, end_dt


def dimension(instance=None):
    return ("Instance", instance) if instance else ("Service", "reviews")


def metric_statistics(metric, statistics, start, end, period, instance=None):
    name, value = dimension(instance)
    data = aws("cloudwatch", "get-metric-statistics", "--namespace", NAMESPACE, "--metric-name", metric,
               "--dimensions", f"Name={name},Value={value}", "--start-time", iso(start), "--end-time", iso(end),
               "--period", str(period), "--statistics", *statistics)
    return {parse_time(p["Timestamp"]): p for p in data.get("Datapoints", [])}


def metric_data(queries, start, end):
    data = aws("cloudwatch", "get-metric-data", "--start-time", iso(start), "--end-time", iso(end),
               "--metric-data-queries", json.dumps(queries))
    series = {}
    for result in data.get("MetricDataResults", []):
        points = sorted(zip((parse_time(t) for t in result["Timestamps"]), result["Values"]))
        series[result["Id"]] = points
    return series


def query(query_id, metric, stat, period, instance=None):
    name, value = dimension(instance)
    return {
        "Id": query_id,
        "MetricStat": {
            "Metric": {"Namespace": NAMESPACE, "MetricName": metric, "Dimensions": [{"Name": name, "Value": value}]},
            "Period": period,
            "Stat": stat,
        },
        "ReturnData": True,
    }
