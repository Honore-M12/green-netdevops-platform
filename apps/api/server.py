"""Small HTTP workload: requested CPU time, not a sleep."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class WorkHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/health":
            self.respond(200, {"status": "ok"})
            return
        if parsed.path != "/work":
            self.respond(404, {"error": "not found"})
            return
        try:
            values = parse_qs(parsed.query, keep_blank_values=True).get("ms", ["50"])
            if len(values) != 1:
                raise ValueError
            duration = int(values[0])
            if not 1 <= duration <= 500:
                raise ValueError
        except ValueError:
            self.respond(400, {"error": "ms must be an integer between 1 and 500"})
            return
        start = time.thread_time_ns()
        deadline = start + duration * 1_000_000
        acc = 1
        while time.thread_time_ns() < deadline:
            for i in range(256):
                acc = (acc * 31 + i) % 1_000_003
        self.respond(
            200,
            {
                "status": "ok",
                "cpu_ms": (time.thread_time_ns() - start) / 1e6,
                "value": acc,
            },
        )

    def log_message(self, *_args):
        # Avoid unbounded per-request log volume during experiments.
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), WorkHandler).serve_forever()
