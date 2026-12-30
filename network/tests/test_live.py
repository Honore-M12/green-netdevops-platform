"""Real isolated network integration checks; run before optimizer live mode."""

import concurrent.futures
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from backend import LINKS, PREFIX  # noqa: E402

API = os.getenv("NETWORK_API_URL", "http://127.0.0.1:8080").rstrip("/")
PROM = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")


def request(method, path, expected=200):
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, method=method), timeout=5) as response:
            code, body = response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        code, body = exc.code, json.load(exc)
    elapsed = time.monotonic() - start
    assert code == expected, (method, path, code, body)
    assert elapsed < 5, (path, elapsed)
    print(f"{method} {path}: {code}, {elapsed:.3f}s", flush=True)
    return body


def ping(key, expected):
    command = ["docker", "exec", PREFIX + LINKS[key].node,
               "ping", "-I", "eth1", "-c", "1", "-W", "2", "10.50.1.2"]
    end = time.monotonic() + (30 if expected else 3)
    while True:
        p = subprocess.run(command, capture_output=True, timeout=4)
        if (p.returncode == 0) == expected:
            return
        if time.monotonic() >= end:
            raise AssertionError(f"{key} unexpected connectivity state")
        time.sleep(1)


def prom(expr):
    url = PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(url, timeout=10) as response:
        payload = json.load(response)
    assert payload["status"] == "success"
    return payload["data"]["result"]


def wait_for(fn, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if fn():
                return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise AssertionError("Expected Prometheus samples did not arrive")


def main():
    assert request("GET", "/health") == {"status": "ok"}
    rows = request("GET", "/links")["links"]
    assert len(rows) == 4
    for row in rows:
        link = LINKS[row["link_id"]]
        assert (row["node"], row["router"], row["interface"], row["status"]) == (
            link.node, link.router, link.interface, "up")
    for router in ("r1", "r2", "r3"):
        neighbors = subprocess.check_output(["docker", "exec", PREFIX + router,
                                            "vtysh", "-c", "show ip ospf neighbor"],
                                           text=True, timeout=8)
        print(f"{router} OSPF neighbors:\n{neighbors}")
        assert sum("Full/" in line or "Full " in line for line in neighbors.splitlines()) >= 2, router
    request("GET", "/links/UNKNOWN", 404)
    assert "error" in request("POST", "/links/LINK-S0/disable", 500)
    assert "error" in request("POST", "/links/LINK-A0/disable", 500)
    try:
        for key in ("LINK-A1", "LINK-A2"):
            ping(key, True)
            assert request("POST", f"/links/{key}/disable") == {"link_id": key, "status": "down"}
            assert request("POST", f"/links/{key}/disable") == {"link_id": key, "status": "down"}
            assert request("GET", f"/links/{key}")["status"] == "down"
            ping(key, False)
            # Wait for an actual down observation and the modeled 2 W reduction.
            wait_for(lambda: any(row["metric"].get("link_id") == key and float(row["value"][1]) == 0
                                 for row in prom("network_interface_status")))
            wait_for(lambda: any(float(row["value"][1]) == 6 for row in prom("green_network_power_watts")))
            assert request("POST", f"/links/{key}/enable") == {"link_id": key, "status": "up"}
            assert request("POST", f"/links/{key}/enable") == {"link_id": key, "status": "up"}
            ping(key, True)
            wait_for(lambda: any(float(row["value"][1]) == 8 for row in prom("green_network_power_watts")))
            print(f"PASS: {key} shutdown/no shutdown, actual reachability and 2 W model transition")
    finally:
        assert request("POST", "/links/reset") == {"reset": True, "links": 4}

    # Run a 25 s burst to span at least one full 15 s Prometheus scrape window.
    destinations = {"LINK-S0": ("10.50.2.2", 5204), "LINK-A0": ("10.50.1.2", 5201),
                    "LINK-A1": ("10.50.1.2", 5202), "LINK-A2": ("10.50.1.2", 5203)}
    def test_burst(k):
        link = LINKS[k]
        dest, port = destinations[k]
        return subprocess.run(["docker", "exec", PREFIX + link.node, "iperf3",
                               "-c", dest, "-B", link.address, "-p", str(port),
                               "-u", "-b", "1M", "-t", "25", "-J"],
                              capture_output=True, text=True, timeout=35)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(test_burst, k) for k in LINKS]
        def traffic_seen():
            rows = prom("network_interface_bytes_per_second")
            return {r["metric"].get("link_id") for r in rows if float(r["value"][1]) > 5000} == set(LINKS)
        wait_for(traffic_seen, timeout=30)
        for future in futures:
            outcome = future.result()
            assert outcome.returncode == 0, outcome.stderr or outcome.stdout
    print("PASS: actual UDP iperf3 traffic measured on all four links")
    wait_for(lambda: any(float(row["value"][1]) == 8 for row in prom("green_network_power_watts")))
    wait_for(lambda: bool(prom("green_total_power_watts")))
    print("PASS: Prometheus full node + network power model")
    print(json.dumps(prom("green_total_power_watts"), indent=2))


if __name__ == "__main__":
    main()
