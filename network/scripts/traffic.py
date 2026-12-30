"""Controlled UDP lab traffic following measured node CPU utilization."""

import argparse
import concurrent.futures
import json
import math
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from backend import LINKS, PREFIX  # noqa: E402

PROM = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
API = os.getenv("NETWORK_API_URL", "http://127.0.0.1:8080").rstrip("/")
DESTINATIONS = {
    "LINK-S0": ("10.50.2.2", 5204),
    "LINK-A0": ("10.50.1.2", 5201),
    "LINK-A1": ("10.50.1.2", 5202),
    "LINK-A2": ("10.50.1.2", 5203),
}


def get_json(url):
    with urllib.request.urlopen(url, timeout=4) as resp:
        return json.load(resp)


def node_metric(name):
    result = get_json(PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": name}))
    if result.get("status") != "success":
        raise RuntimeError(f"Metric unavailable: {name}")
    data = {}
    for item in result["data"]["result"]:
        key = item["metric"]["node"]
        val = float(item["value"][1])
        if key in data or not math.isfinite(val):
            raise RuntimeError(f"Invalid node metric: {name}")
        data[key] = val
    return data


def burst(key, bitrate, seconds):
    link = LINKS[key]
    dest, port = DESTINATIONS[key]
    args = ["docker", "exec", PREFIX + link.node, "iperf3", "-c", dest,
            "-B", link.address, "-p", str(port), "-u", "-b", str(bitrate),
            "-t", str(seconds), "-J", "--connect-timeout", "1500"]
    p = subprocess.run(args, capture_output=True, text=True, timeout=seconds + 4)
    if p.returncode:
        print(f"{key}: traffic interrupted or failed ({p.returncode})", flush=True)
        return False
    print(f"{key}: {bitrate} bit/s offered during {seconds}s", flush=True)
    return True


def cycle(fixed_bps=None, seconds=6):
    states = {row["link_id"]: row["status"] for row in get_json(API + "/links")["links"]}
    if set(states) != set(LINKS):
        raise RuntimeError("Incomplete link status")
    rates = {}
    if fixed_bps is None:
        active = node_metric("green_node_active")
        utilization = node_metric("green_node_cpu_utilization")
        for key, link in LINKS.items():
            if active.get(link.node) == 0 or states[key] != "up":
                continue
            if link.node not in utilization or active.get(link.node) != 1:
                raise RuntimeError(f"Missing active-node utilization: {link.node}")
            # 100 kbit/s idle floor + up to 9.9 Mbit/s at full utilization.
            rate = utilization[link.node]
            if not 0 <= rate <= 1:
                raise RuntimeError("Utilization outside contract")
            rates[key] = int(100000 + 9900000 * rate)
    else:
        rates = {key: fixed_bps for key in LINKS if states[key] == "up"}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        result = list(pool.map(lambda item: burst(item[0], item[1], seconds), rates.items()))
    return all(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--fixed-bps", type=int, help="Connectivity validation only; omit for experiments")
    args = parser.parse_args()
    if args.fixed_bps is not None and not 1000 <= args.fixed_bps <= 10000000:
        parser.error("Validation bitrate must be 1 kbit/s to 10 Mbit/s")
    while True:
        try:
            success = cycle(args.fixed_bps)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"Traffic skipped: {exc}", flush=True)
            success = False
        if args.once:
            raise SystemExit(0 if success else 1)
        time.sleep(4)


if __name__ == "__main__":
    main()
