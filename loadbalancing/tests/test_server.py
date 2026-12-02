import http.client
import json
import os
import sys
import threading
import unittest
from decimal import Decimal
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "app"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "serverless", "src"))
os.environ["INSTANCE_ID"] = "test-instance"

import handler  # noqa: E402
import server  # noqa: E402


class FakeTable:
    def __init__(self):
        self.items = {}

    def put_item(self, Item):
        self.items[Item["id"]] = {k: Decimal(v) if isinstance(v, int) else v for k, v in Item.items()}

    def get_item(self, Key):
        item = self.items.get(Key["id"])
        return {"Item": item} if item else {}

    def delete_item(self, Key, ReturnValues):
        item = self.items.pop(Key["id"], None)
        return {"Attributes": item} if item else {}

    def scan(self, **kwargs):
        return {"Items": list(self.items.values())}


class ToEventTests(unittest.TestCase):
    def test_collection_route(self):
        event = server.to_event("GET", "/reviews?productId=abc", {}, b"")
        self.assertEqual(event["resource"], "/reviews")
        self.assertEqual(event["queryStringParameters"], {"productId": "abc"})
        self.assertIsNone(event["body"])

    def test_item_route(self):
        event = server.to_event("DELETE", "/reviews/123", {}, b"")
        self.assertEqual(event["resource"], "/reviews/{id}")
        self.assertEqual(event["pathParameters"], {"id": "123"})

    def test_unknown_route(self):
        self.assertIsNone(server.to_event("GET", "/other", {}, b""))
        self.assertIsNone(server.to_event("GET", "/reviews/1/2", {}, b""))

    def test_body_is_decoded(self):
        event = server.to_event("POST", "/reviews", {}, "коментар".encode())
        self.assertEqual(event["body"], "коментар")
        self.assertFalse(event["isBase64Encoded"])


class HttpServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.RequestHandler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        handler._table = FakeTable()
        self.healthy = True
        server.check_table = self.fake_check
        server.chaos.update(failRate=0.0, delayMs=0)
        server.publisher = None

    def tearDown(self):
        server.chaos.update(failRate=0.0, delayMs=0)
        server.publisher = None

    def fake_check(self):
        if not self.healthy:
            raise ConnectionError("down")

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, resp.getheader("X-Instance-Id"), json.loads(data) if data else None

    def test_every_response_has_instance_id(self):
        for path in ("/whoami", "/health", "/reviews", "/other"):
            self.assertEqual(self.call("GET", path)[1], "test-instance")

    def test_whoami(self):
        status, _, body = self.call("GET", "/whoami")
        self.assertEqual(status, 200)
        self.assertEqual(body["instance"], "test-instance")

    def test_health_reflects_dynamodb(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        self.healthy = False
        status, _, body = self.call("GET", "/health")
        self.assertEqual(status, 503)
        self.assertEqual(body["status"], "unhealthy")

    def test_crud_goes_through_lambda_handler(self):
        status, _, created = self.call("POST", "/reviews", {
            "productId": "11111111-1111-1111-1111-111111111111", "rating": 4, "comment": "ok"})
        self.assertEqual(status, 201)
        self.assertEqual(self.call("GET", f"/reviews/{created['id']}")[0], 200)
        self.assertEqual(self.call("DELETE", f"/reviews/{created['id']}")[0], 204)
        self.assertEqual(self.call("GET", f"/reviews/{created['id']}")[0], 404)

    def test_unknown_route_returns_404(self):
        self.assertEqual(self.call("GET", "/other")[0], 404)

    def test_chaos_fail_rate_one_returns_500(self):
        status, _, body = self.call("POST", "/chaos", {"failRate": 1})
        self.assertEqual((status, body["failRate"]), (200, 1))
        self.assertEqual(self.call("GET", "/reviews")[0], 500)
        self.assertEqual(self.call("GET", "/health")[0], 200)
        self.call("POST", "/chaos", {"failRate": 0})
        self.assertEqual(self.call("GET", "/reviews")[0], 200)

    def test_chaos_rejects_bad_values(self):
        self.assertEqual(self.call("POST", "/chaos", {"failRate": 2})[0], 400)
        self.assertEqual(self.call("POST", "/chaos", {"delayMs": -1})[0], 400)
        self.assertEqual(self.call("GET", "/chaos")[2]["failRate"], 0.0)

    def test_requests_are_recorded_but_service_paths_are_not(self):
        recorded = []

        class Recorder:
            def record(self, status, latency_ms):
                recorded.append(status)

        server.publisher = Recorder()
        self.call("GET", "/reviews")
        self.call("GET", "/other")
        self.call("GET", "/health")
        self.call("GET", "/whoami")
        self.call("GET", "/chaos")
        self.assertEqual(recorded, [200, 404])


if __name__ == "__main__":
    unittest.main()
