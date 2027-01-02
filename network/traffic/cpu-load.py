import argparse
import os
import subprocess
from pathlib import Path

import httpx
import yaml


ROOT = Path(__file__).resolve().parent

LINKS_FILE = ROOT.parent / "playbooks/vars/links.yml"

links = yaml.safe_load(
    LINKS_FILE.read_text()
)["network_links"]

parser = argparse.ArgumentParser()

parser.add_argument("link", choices=links)
parser.add_argument("--simulate", type=float)
parser.add_argument("--apply", action="store_true")

args = parser.parse_args()

node = links[args.link]["node"]
cpu = args.simulate

if cpu is not None and args.apply:
    parser.error("Simulation incompatible with --apply")

if cpu is None:

    url = os.getenv(
        "PROMETHEUS_URL",
        "http://127.0.0.1:9090"
    ).rstrip("/")

    metric = (
        f'green_node_cpu_utilization{{node="{node}"}}'
    )

    query = (
        f'{metric} and '
        f'(time() - timestamp({metric}) <= 60)'
    )

    response = httpx.get(
        url + "/api/v1/query",
        params={"query": query},
        timeout=5,
        trust_env=False,
    )

    response.raise_for_status()

    rows = response.json()["data"]["result"]

    if (
        len(rows) != 1
        or rows[0]["metric"].get("node") != node
    ):
        raise SystemExit(
            "Missing, stale or ambiguous CPU metric"
        )

    cpu = float(rows[0]["value"][1])

if not 0 <= cpu <= 1:
    parser.error("CPU must be between 0 and 1")

pct = int(cpu * 100 + 0.5)

command = [
    "bash",
    str(ROOT / "load.sh"),
    args.link,
    str(pct),
    "60",
]

print("====================================")
print(" GREEN NETDEVOPS - CPU LOAD CONTROL")
print("====================================")
print(f"Link        : {args.link}")
print(f"Node        : {node}")
print(f"CPU         : {cpu * 100:.2f}%")
print(f"Target load : {pct}%")
print("====================================")

if args.apply:
    subprocess.run(command, check=True)
else:
    print("[DRY-RUN]", *command)
