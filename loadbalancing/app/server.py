import base64
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import handler

INSTANCE_ID = os.environ.get("INSTANCE_ID") or socket.gethostname()
HOSTNAME = socket.gethostname()
STARTED_AT = time.time()


def to_event(method, raw_path, headers, body):
    url = urlsplit(raw_path)
    parts = [p for p in url.path.split("/") if p]
    if parts == ["reviews"]:
        resource, path_params = "/reviews", None
    elif len(parts) == 2 and parts[0] == "reviews":
        resource, path_params = "/reviews/{id}", {"id": parts[1]}
    else:
        return None

    event = {
        "httpMethod": method,
        "resource": resource,
        "path": url.path,
        "pathParameters": path_params,
        "queryStringParameters": dict(parse_qsl(url.query)) or None,
        "headers": dict(headers),
        "body": None,
        "isBase64Encoded": False,
    }
    if body:
        try:
            event["body"] = body.decode("utf-8")
        except UnicodeDecodeError:
            event["body"] = base64.b64encode(body).decode("ascii")
            event["isBase64Encoded"] = True
    return event


def check_table():
    table = handler.get_table()
    table.meta.client.describe_table(TableName=table.name)


def health():
    try:
        check_table()
    except Exception as error:
        return 503, {"status": "unhealthy", "instance": INSTANCE_ID, "dynamodb": type(error).__name__}
    return 200, {"status": "healthy", "instance": INSTANCE_ID, "dynamodb": "ok"}


def whoami():
    return 200, {
        "instance": INSTANCE_ID,
        "hostname": HOSTNAME,
        "pid": os.getpid(),
        "uptimeSeconds": round(time.time() - STARTED_AT, 1),
    }


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "reviews-instance"

    def handle_any(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        path = urlsplit(self.path).path

        if path == "/health":
            status, payload = health()
            return self.send_json(status, payload)
        if path == "/whoami":
            status, payload = whoami()
            return self.send_json(status, payload)

        event = to_event(self.command, self.path, self.headers, body)
        if event is None:
            return self.send_json(404, {"error": "Route not found."})
        result = handler.lambda_handler(event, None)
        self.send_raw(result["statusCode"], result.get("headers") or {}, (result.get("body") or "").encode("utf-8"))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_raw(status, {"Content-Type": "application/json; charset=utf-8"}, body)

    def send_raw(self, status, headers, body):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("X-Instance-Id", INSTANCE_ID)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, fmt, *args):
        if not self.path.startswith("/health"):
            sys.stdout.write(f"{self.log_date_time_string()} {INSTANCE_ID} {fmt % args}\n")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = Server(("0.0.0.0", port), RequestHandler)

    def stop(signum, frame):
        print(f"{INSTANCE_ID}: signal {signum}, shutting down", flush=True)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"{INSTANCE_ID} ({HOSTNAME}) listening on :{port}", flush=True)
    server.serve_forever()
    server.server_close()


if __name__ == "__main__":
    main()
