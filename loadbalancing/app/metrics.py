import threading
import time
from datetime import datetime, timezone


class MetricsPublisher:
    def __init__(self, namespace, instance, flush_seconds=10, service="reviews", client=None):
        self.namespace = namespace
        self.instance = instance
        self.flush_seconds = flush_seconds
        self.service = service
        self._client = client
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._reset()

    def _reset(self):
        self.requests = 0
        self.errors = 0
        self.client_errors = 0
        self.latency_sum = 0.0
        self.latency_min = None
        self.latency_max = None

    def record(self, status, latency_ms):
        with self._lock:
            self.requests += 1
            if status >= 500:
                self.errors += 1
            elif status >= 400:
                self.client_errors += 1
            self.latency_sum += latency_ms
            self.latency_min = latency_ms if self.latency_min is None else min(self.latency_min, latency_ms)
            self.latency_max = latency_ms if self.latency_max is None else max(self.latency_max, latency_ms)

    def snapshot(self):
        with self._lock:
            data = {
                "requests": self.requests,
                "errors": self.errors,
                "client_errors": self.client_errors,
                "latency_sum": self.latency_sum,
                "latency_min": self.latency_min,
                "latency_max": self.latency_max,
            }
            self._reset()
        return data

    def build_metric_data(self, data, timestamp=None):
        timestamp = timestamp or datetime.now(timezone.utc)
        dimension_sets = [
            [{"Name": "Service", "Value": self.service}],
            [{"Name": "Instance", "Value": self.instance}],
        ]
        result = []
        for dims in dimension_sets:
            def metric(name, unit, **value):
                result.append({"MetricName": name, "Dimensions": dims, "Timestamp": timestamp, "Unit": unit, **value})

            metric("Requests", "Count", Value=data["requests"])
            metric("Errors", "Count", Value=data["errors"])
            metric("ClientErrors", "Count", Value=data["client_errors"])
            if data["requests"]:
                metric("ErrorRate", "Percent", Value=round(100.0 * data["errors"] / data["requests"], 3))
                metric("Latency", "Milliseconds", StatisticValues={
                    "SampleCount": data["requests"],
                    "Sum": round(data["latency_sum"], 3),
                    "Minimum": round(data["latency_min"], 3),
                    "Maximum": round(data["latency_max"], 3),
                })
        return result

    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("cloudwatch")
        return self._client

    def flush(self):
        data = self.snapshot()
        try:
            self.client().put_metric_data(Namespace=self.namespace, MetricData=self.build_metric_data(data))
        except Exception as error:
            print(f"{self.instance}: PutMetricData failed: {type(error).__name__}: {error}", flush=True)
        return data

    def run(self):
        while not self._stop.wait(self.flush_seconds):
            self.flush()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def stop(self):
        self._stop.set()
        self.flush()
