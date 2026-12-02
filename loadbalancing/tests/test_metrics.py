import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from metrics import MetricsPublisher  # noqa: E402


class FakeCloudWatch:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def put_metric_data(self, Namespace, MetricData):
        if self.fail:
            raise ConnectionError("down")
        self.calls.append((Namespace, MetricData))


def by_name(metric_data, dimension):
    return {m["MetricName"]: m for m in metric_data if m["Dimensions"][0]["Name"] == dimension}


class MetricsPublisherTests(unittest.TestCase):
    def setUp(self):
        self.cw = FakeCloudWatch()
        self.pub = MetricsPublisher("Test/NS", "app7", client=self.cw)

    def test_counts_requests_errors_and_latency(self):
        for status, ms in ((200, 10), (201, 20), (404, 5), (500, 45)):
            self.pub.record(status, ms)
        data = self.pub.flush()
        self.assertEqual((data["requests"], data["errors"], data["client_errors"]), (4, 1, 1))

        namespace, metric_data = self.cw.calls[0]
        self.assertEqual(namespace, "Test/NS")
        service = by_name(metric_data, "Service")
        self.assertEqual(service["Requests"]["Value"], 4)
        self.assertEqual(service["Errors"]["Value"], 1)
        self.assertEqual(service["ClientErrors"]["Value"], 1)
        self.assertEqual(service["ErrorRate"]["Value"], 25.0)
        self.assertEqual(service["ErrorRate"]["Unit"], "Percent")
        self.assertEqual(service["Latency"]["StatisticValues"],
                         {"SampleCount": 4, "Sum": 80.0, "Minimum": 5.0, "Maximum": 45.0})

    def test_dimensions_do_not_overlap(self):
        self.pub.record(200, 1)
        self.pub.flush()
        dims = {tuple(d["Name"] for d in m["Dimensions"]) for m in self.cw.calls[0][1]}
        self.assertEqual(dims, {("Service",), ("Instance",)})
        instance = by_name(self.cw.calls[0][1], "Instance")
        self.assertEqual(instance["Requests"]["Dimensions"], [{"Name": "Instance", "Value": "app7"}])

    def test_flush_resets_counters(self):
        self.pub.record(200, 1)
        self.pub.flush()
        self.pub.flush()
        service = by_name(self.cw.calls[1][1], "Service")
        self.assertEqual(service["Requests"]["Value"], 0)
        self.assertNotIn("Latency", service)
        self.assertNotIn("ErrorRate", service)

    def test_publish_failure_does_not_raise(self):
        pub = MetricsPublisher("Test/NS", "app7", client=FakeCloudWatch(fail=True))
        pub.record(200, 1)
        self.assertEqual(pub.flush()["requests"], 1)


if __name__ == "__main__":
    unittest.main()
