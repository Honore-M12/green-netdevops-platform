from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import json
import time


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/health":
            self.reply(200, {"status": "ok"})
        elif url.path == "/work":
            try:
                ms = int(parse_qs(url.query).get("ms", ["50"])[0])
                if not 0 <= ms <= 1000:
                    raise ValueError()
            except ValueError:
                self.reply(400, {"error": "ms doit être compris entre 0 et 1000"})
                return
            end = time.thread_time() + ms / 1000
            value = 1
            while time.thread_time() < end:
                value = (value * 17 + 13) % 1000003
            self.reply(200, {"status": "ok", "ms": ms})
        else:
            self.reply(404, {"error": "route inconnue"})

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
