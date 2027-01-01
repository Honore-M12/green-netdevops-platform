"""CPU workload for the R1 application."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/health":
            self.reply(200, {"status": "ok"})
            return
        if url.path != "/work":
            self.reply(404, {"error": "route inconnue"})
            return
        try:
            query = parse_qs(url.query, keep_blank_values=True)
            values = query.get("ms", ["50"])
            if set(query) - {"ms"} or len(values) != 1:
                raise ValueError
            ms = int(values[0])
            if not 1 <= ms <= 500:
                raise ValueError
        except ValueError:
            self.reply(400, {"error": "ms doit être un entier entre 1 et 500"})
            return
        start = time.thread_time_ns()
        end = start + ms * 1_000_000
        value = 1
        while time.thread_time_ns() < end:
            for i in range(256):
                value = (value * 31 + i) % 1_000_003
        self.reply(
            200, {"status": "ok", "cpu_ms": (time.thread_time_ns() - start) / 1e6, "value": value}
        )

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
