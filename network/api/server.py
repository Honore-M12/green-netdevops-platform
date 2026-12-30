"""Loopback control API and separate read-only Prometheus endpoint."""

import argparse
import ipaddress
import json
import logging
import os
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from backend import DockerBackend, LINKS, NetworkFailure, link_payload

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("green-network")


class AnsibleDriver:
    def run(self, action, link_id):
        if action not in {"disable", "enable", "verify", "reset"} or link_id not in (*LINKS, "ALL"):
            raise NetworkFailure("Invalid playbook invocation")
        ansible = ROOT / ".venv/bin/ansible-playbook"
        args = [str(ansible), "-i", "localhost,", str(ROOT / "playbooks" / f"{action}.yml"),
                "-e", json.dumps({"green_link_id": link_id})]
        env = {**os.environ, "ANSIBLE_NOCOLOR": "1", "ANSIBLE_LOCAL_TEMP": str(ROOT / ".runtime/ansible")}
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, start_new_session=True, env=env)
        try:
            output, _ = p.communicate(timeout=3.5)
        except subprocess.TimeoutExpired as exc:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise NetworkFailure("Ansible operation timed out; interface must be reverified") from exc
        if p.returncode:
            LOG.error("Ansible %s %s failed: %s", action, link_id, output[-3000:])
            raise NetworkFailure(f"Ansible {action} failed for {link_id}")


class NetworkService:
    def __init__(self, backend, driver):
        self.backend, self.driver = backend, driver
        self.lock = threading.Lock()

    def handle(self, method, path):
        if not self.lock.acquire(timeout=0.15):
            return 500, {"error": "Network operation in progress"}
        try:
            return self._handle(method, path)
        except (NetworkFailure, OSError, ValueError) as exc:
            LOG.warning("Operation failed: %s", exc)
            return 500, {"error": str(exc)}
        finally:
            self.lock.release()

    def _handle(self, method, path):
        parts = urlsplit(path).path.strip("/").split("/")
        if method == "GET" and parts == ["health"]:
            self.backend.inventory()
            return 200, {"status": "ok"}
        if method == "GET" and parts == ["links"]:
            inventory = self.backend.inventory()
            return 200, {"links": [link_payload(key, inventory[key]) for key in LINKS]}
        if method == "POST" and parts == ["links", "reset"]:
            self.driver.run("reset", "ALL")
            if any(state.status != "up" for state in self.backend.inventory().values()):
                raise NetworkFailure("Reset verification failed")
            return 200, {"reset": True, "links": 4}
        if len(parts) >= 2 and parts[0] == "links" and parts[1] in LINKS:
            key = parts[1]
            if method == "GET" and len(parts) == 2:
                self.driver.run("verify", key)
                return 200, link_payload(key, self.backend.observe(key))
            if method == "POST" and len(parts) == 3 and parts[2] in {"disable", "enable"}:
                action = parts[2]
                if action == "disable" and LINKS[key].protected:
                    raise NetworkFailure("Protected link cannot be disabled")
                self.driver.run(action, key)
                actual = self.backend.observe(key).status
                if actual != ("down" if action == "disable" else "up"):
                    raise NetworkFailure("Link verification failed after playbook")
                return 200, {"link_id": key, "status": actual}
        return 404, {"error": "Unknown route or link"}


class MetricsSampler:
    def __init__(self, backend):
        self.backend = backend
        self.lock = threading.Lock()
        self.snapshot = None
        self.previous = None

    def once(self):
        try:
            observed = self.backend.inventory()
            now = time.monotonic()
            rates = {}
            if self.previous:
                old_time, previous = self.previous
                elapsed = now - old_time
                if 0 < elapsed <= 10:
                    for key, point in observed.items():
                        last = previous[key]
                        if (point.ifindex == last.ifindex and point.received >= last.received
                                and point.sent >= last.sent):
                            rates[key] = (point.received - last.received + point.sent - last.sent) / elapsed
            self.previous = now, observed
            with self.lock:
                self.snapshot = now, observed, rates
        except (NetworkFailure, OSError, ValueError) as exc:
            LOG.warning("Metrics sample failed: %s", exc)
            self.previous = None
            with self.lock:
                self.snapshot = None

    def run(self):
        while True:
            self.once()
            time.sleep(2)

    def render(self):
        with self.lock:
            current = self.snapshot
        if not current or time.monotonic() - current[0] > 8:
            raise NetworkFailure("Network measurement unavailable")
        _, states, rates = current
        rows = [
            "# HELP network_interface_status Operational lab link state (1 up, 0 down).",
            "# TYPE network_interface_status gauge",
        ]
        def labels(key):
            link = LINKS[key]
            return f'link_id="{key}",router="{link.router}",interface="{link.interface}",node="{link.node}"'
        for key, state in states.items():
            rows.append(f"network_interface_status{{{labels(key)}}} {int(state.status == 'up')}")
        rows.extend(["# HELP network_interface_bytes_per_second Combined RX and TX interface throughput.",
                     "# TYPE network_interface_bytes_per_second gauge"])
        for key, value in rates.items():
            rows.append(f"network_interface_bytes_per_second{{{labels(key)}}} {value:.9g}")
        return ("\n".join(rows) + "\n").encode()


def handler_for(service):
    class Handler(BaseHTTPRequestHandler):
        def _dispatch(self):
            code, payload = service.handle(self.command, self.path)
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = _dispatch
        do_POST = _dispatch

        def log_message(self, format, *args):
            LOG.debug(format, *args)

    return Handler


def metrics_handler(sampler):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                body = sampler.render()
            except NetworkFailure as exc:
                self.send_error(503, str(exc))
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--metrics-bind", required=True)
    parser.add_argument("--api-port", type=int, default=8080)
    args = parser.parse_args()
    ip = ipaddress.ip_address(args.metrics_bind)
    if ip.version != 4 or not ip.is_private or ip.is_unspecified:
        parser.error("Metrics must bind to the isolated Docker bridge gateway")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    backend = DockerBackend()
    backend.inventory()
    service = NetworkService(backend, AnsibleDriver())
    sampler = MetricsSampler(backend)
    if not 1024 <= args.api_port <= 65535:
        parser.error("Invalid API port")
    api = ThreadingHTTPServer(("127.0.0.1", args.api_port), handler_for(service))
    metrics = ThreadingHTTPServer((str(ip), 9108), metrics_handler(sampler))
    threading.Thread(target=sampler.run, daemon=True).start()
    threading.Thread(target=metrics.serve_forever, daemon=True).start()
    LOG.info("Control API 127.0.0.1:%s, read-only metrics %s:9108", args.api_port, ip)
    api.serve_forever()


if __name__ == "__main__":
    main()
