import logging
import subprocess
import time
from pathlib import Path
from threading import Lock

import yaml

from fastapi import FastAPI, Response, HTTPException
from prometheus_client import (
    CollectorRegistry,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

BASE_DIR = Path(__file__).resolve().parent
LINKS_FILE = BASE_DIR.parent / "playbooks" / "vars" / "links.yml"

with LINKS_FILE.open(encoding="utf-8") as file:
    NETWORK_LINKS = yaml.safe_load(file)["network_links"]

app = FastAPI(
    title="Green NetDevOps Network Exporter",
    version="1.0.0",
)

logger = logging.getLogger("uvicorn.error")

previous_samples = {}
collection_lock = Lock()

LABELS = ["link_id", "router", "interface", "node"]


def read_interface(link):
    interface = link["interface"]
    container = link["container"]

    base = f"/sys/class/net/{interface}"

    command = [
        "sudo", "-n", "docker", "exec",
        container, "cat",
        f"{base}/operstate",
        f"{base}/statistics/rx_bytes",
        f"{base}/statistics/tx_bytes",
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    )

    state, rx, tx = result.stdout.strip().splitlines()

    if state not in ("up", "down"):
        raise ValueError("Unexpected interface state")

    return {
        "status": 1 if state == "up" else 0,
        "rx": int(rx),
        "tx": int(tx),
        "time": time.monotonic(),
    }


def calculate_rate(previous, current):
    if previous is None:
        return None

    elapsed = current["time"] - previous["time"]
    rx_delta = current["rx"] - previous["rx"]
    tx_delta = current["tx"] - previous["tx"]

    if elapsed <= 0 or rx_delta < 0 or tx_delta < 0:
        return None

    return (rx_delta + tx_delta) / elapsed


def collect_metrics():
    registry = CollectorRegistry()

    status_metric = Gauge(
        "network_interface_status",
        "Network interface operational status (1 up, 0 down)",
        LABELS,
        registry=registry,
    )

    traffic_metric = Gauge(
        "network_interface_bytes_per_second",
        "Combined RX and TX throughput in bytes per second",
        LABELS,
        registry=registry,
    )

    samples = {}

    for link_id, link in NETWORK_LINKS.items():
        current = read_interface(link)
        samples[link_id] = current

        labels = {
            "link_id": link_id,
            "router": link["router"],
            "interface": link["interface"],
            "node": link["node"],
        }

        status_metric.labels(**labels).set(
            current["status"]
        )

        rate = calculate_rate(
            previous_samples.get(link_id),
            current,
        )

        if rate is not None:
            traffic_metric.labels(**labels).set(rate)

    previous_samples.update(samples)

    return generate_latest(registry)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "configured_links": len(NETWORK_LINKS),
    }


@app.get("/metrics")
def metrics():
    with collection_lock:
        try:
            data = collect_metrics()

            return Response(
                content=data,
                headers={"Content-Type": CONTENT_TYPE_LATEST},
            )

        except (
            subprocess.SubprocessError,
            OSError,
            ValueError,
            KeyError,
        ) as exc:
            logger.exception("Network collection failed")

            raise HTTPException(
                status_code=503,
                detail="Network metrics unavailable",
            ) from exc
