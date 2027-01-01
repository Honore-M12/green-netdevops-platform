import csv
import subprocess
import time
import statistics
import math
from pathlib import Path
from urllib.request import urlopen

from prometheus_client.parser import text_string_to_metric_families

BASE = Path(__file__).resolve().parent
SCRIPT = BASE / "traffic.sh"
METRICS = "http://127.0.0.1:9108/metrics"
RESULTS = Path.home() / "traffic-results.csv"

SCENARIOS = [
    ("LOW", 0, 10),
    ("MEDIUM", 0, 50),
    ("HIGH", 0, 80),
    ("SIMULTANEOUS", 20, 40),
]

LINKS = ["LINK-A1", "LINK-A2"]


def traffic(*args):
    subprocess.run(
        [str(SCRIPT), *map(str, args)],
        check=True,
    )


def collect():
    with urlopen(METRICS, timeout=15) as response:
        data = response.read().decode()

    rates = {}

    for family in text_string_to_metric_families(data):
        for sample in family.samples:
            if sample.name == "network_interface_bytes_per_second":
                link = sample.labels["link_id"]
                rates[link] = sample.value * 8 / 1_000_000

    return rates


def validate(target, measured):
    if not math.isfinite(measured):
        return "FAIL"

    if target == 0:
        return "PASS" if measured < 0.1 else "FAIL"

    error = abs(measured - target) / target * 100
    return "PASS" if error <= 10 else "FAIL"


def run_scenario(name, rate_a1, rate_a2):
    targets = {
        "LINK-A1": rate_a1,
        "LINK-A2": rate_a2,
    }

    samples = {link: [] for link in LINKS}
    started = []

    print("\n==================================")
    print("SCENARIO:", name)
    print("==================================")

    try:
        for link, rate in targets.items():
            if rate > 0:
                traffic("start", link, rate, 60)
                started.append(link)

        time.sleep(3)

        # Initialize measurement interval
        collect()

        for index in range(3):
            time.sleep(5)
            rates = collect()

            print(f"Measurement {index + 1}")

            for link in LINKS:
                value = rates[link]
                samples[link].append(value)
                print(f"{link}: {value:.3f} Mbit/s")

        rows = []

        for link in LINKS:
            measured = statistics.median(samples[link])
            target = targets[link]
            result = validate(target, measured)

            print(
                f"[{result}] {link} "
                f"target={target} "
                f"measured={measured:.3f} Mbit/s"
            )

            rows.append([
                name,
                link,
                target,
                round(measured, 3),
                result,
            ])

        return rows

    finally:
        for link in started:
            subprocess.run(
                [str(SCRIPT), "stop", link],
                check=False,
            )

        time.sleep(3)


def main():
    active = subprocess.check_output(
        [
            "sudo", "-n", "docker", "ps",
            "--filter", "name=green-iperf",
            "--format", "{{.Names}}",
        ],
        text=True,
    ).strip()

    if active:
        raise SystemExit(
            "Existing traffic detected. Stop it before testing."
        )

    results = []

    for scenario in SCENARIOS:
        results.extend(run_scenario(*scenario))

    with RESULTS.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "scenario",
            "link_id",
            "target_mbps",
            "measured_mbps",
            "result",
        ])
        writer.writerows(results)

    passed = sum(row[-1] == "PASS" for row in results)

    print("\n==================================")
    print("TRAFFIC VALIDATION SUMMARY")
    print("==================================")
    print(f"Passed: {passed}/{len(results)}")
    print(f"CSV: {RESULTS}")

    if passed != len(results):
        raise SystemExit(1)

    print("ALL TRAFFIC TESTS PASSED")


if __name__ == "__main__":
    main()
