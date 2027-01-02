import argparse
import json
import math
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

NODE = "k3d-e4-test-agent-0"
LINK = "LINK-A2"
CONTEXT = "k3d-e4-test"

parser = argparse.ArgumentParser()
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()


def kubectl(*arguments):
    result = subprocess.run(
        [
            "kubectl",
            "--context", CONTEXT,
            *arguments,
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    return json.loads(result.stdout)


def cpu_cores(value):
    units = {
        "n": 1e-9,
        "u": 1e-6,
        "m": 1e-3,
    }

    for suffix, factor in units.items():
        if value.endswith(suffix):
            return float(value[:-1]) * factor

    return float(value)


metrics = kubectl(
    "get",
    "--raw",
    f"/apis/metrics.k8s.io/v1beta1/nodes/{NODE}",
)

node = kubectl(
    "get", "node", NODE, "-o", "json"
)

timestamp = datetime.fromisoformat(
    metrics["timestamp"].replace("Z", "+00:00")
)

age = (
    datetime.now(timezone.utc) - timestamp
).total_seconds()

if not 0 <= age <= 60:
    raise SystemExit("Invalid or stale CPU measurement")

usage = cpu_cores(metrics["usage"]["cpu"])

capacity = cpu_cores(
    node["status"]["capacity"]["cpu"]
)

if not (
    math.isfinite(usage)
    and math.isfinite(capacity)
    and capacity > 0
    and usage >= 0
):
    raise SystemExit("Invalid CPU data")

percentage = min(100, usage / capacity * 100)

target = int(percentage + 0.5)

print("========================================")
print(" GREEN NETDEVOPS - E4 CPU CORRELATION")
print("========================================")
print(f"Node          : {NODE}")
print(f"Test link     : {LINK}")
print(f"CPU capacity  : {capacity:.2f} cores")
print(f"CPU usage     : {usage * 1000:.2f} m")
print(f"CPU load      : {percentage:.2f}%")
print(f"Target load   : {target}%")
print(f"Metric age    : {age:.2f} seconds")
print("========================================", flush=True)

command = [
    "bash",
    str(ROOT / "traffic/load.sh"),
    LINK,
    str(target),
    "120",
]

if args.apply:
    subprocess.run(command, check=True)
else:
    print("[DRY-RUN]", *command)
