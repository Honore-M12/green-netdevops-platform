"""Serve measured host package power, not per-container duplicate counters."""

import argparse
import ipaddress
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from probe_rapl import delta, packages


class Sampler:
    def __init__(self):
        self.lock = threading.Lock()
        self.value = None
        self.timestamp = 0.0

    def run(self):
        while True:
            try:
                start = time.monotonic()
                before = packages()
                time.sleep(3)
                after = packages()
                value = delta(before, after, time.monotonic() - start)
                if not math.isfinite(value) or value <= 0:
                    raise ValueError("Counter did not advance")
                with self.lock:
                    self.value, self.timestamp = value, time.monotonic()
            except (OSError, ValueError) as exc:
                with self.lock:
                    self.value = None
                print(f"RAPL unavailable: {exc}", flush=True)
                time.sleep(3)

    def read(self):
        with self.lock:
            if time.monotonic() - self.timestamp > 10:
                return None
            return self.value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", required=True, help="Dedicated k3d Docker bridge gateway IP")
    args = parser.parse_args()
    address = ipaddress.ip_address(args.bind)
    if address.version != 4 or not address.is_private or address.is_unspecified:
        parser.error("Bind to the private Docker bridge address, never a public address.")
    # Fail before opening the endpoint if no real counter can be accessed.
    packages()
    sampler = Sampler()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            value = sampler.read()
            if value is None:
                self.send_error(503, "Physical counter unavailable")
                return
            data = (
                "# HELP green_host_rapl_watts Measured host CPU package power in watts.\n"
                "# TYPE green_host_rapl_watts gauge\n"
                f"green_host_rapl_watts {value:.9g}\n"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    threading.Thread(target=sampler.run, daemon=True).start()
    print(f"RAPL exporter listening on {address}:9109", flush=True)
    ThreadingHTTPServer((str(address), 9109), Handler).serve_forever()


if __name__ == "__main__":
    main()
