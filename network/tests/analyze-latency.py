import csv
import math
import statistics
from pathlib import Path

RESULTS = Path.home() / "r3-results"
INPUT = RESULTS / "api-contract.csv"
OUTPUT = RESULTS / "latency-summary.csv"

THRESHOLD = 5.0

with INPUT.open(encoding="utf-8") as file:
    rows = list(csv.DictReader(file))

if not rows:
    raise SystemExit("No measurements found")


def percentile95(values):
    ordered = sorted(values)
    index = math.ceil(0.95 * len(ordered)) - 1
    return ordered[index]


def analyze(name, selected):
    if not selected:
        raise ValueError(f"No measurements for {name}")

    values = [
        float(row["duration_seconds"])
        for row in selected
    ]

    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError("Invalid latency measurement")

    passed = sum(v < THRESHOLD for v in values)

    result = {
        "category": name,
        "requests": len(values),
        "minimum_s": round(min(values), 4),
        "average_s": round(statistics.mean(values), 4),
        "median_s": round(statistics.median(values), 4),
        "p95_s": round(percentile95(values), 4),
        "maximum_s": round(max(values), 4),
        "compliance_percent": round(
            passed / len(values) * 100, 2
        ),
    }

    print("\n====================================")
    print(name)
    print("====================================")

    for key, value in result.items():
        if key != "category":
            print(f"{key:<22} {value}")

    return result


successful = [
    row for row in rows
    if row["http_code"] == "200"
]

actions = [
    row for row in successful
    if row["method"] == "POST"
]

reset = [
    row for row in actions
    if row["endpoint"] == "/links/reset"
]

individual = [
    row for row in actions
    if row["endpoint"] != "/links/reset"
]

summaries = [
    analyze("ALL_REQUESTS", rows),
    analyze("HTTP_200", successful),
    analyze("NETWORK_ACTIONS", actions),
    analyze("ENABLE_DISABLE", individual),
    analyze("RESET", reset),
]

with OUTPUT.open("w", newline="") as file:
    writer = csv.DictWriter(
        file,
        fieldnames=summaries[0].keys(),
        lineterminator="\n",
    )

    writer.writeheader()
    writer.writerows(summaries)

print("\n====================================")
print("FINAL VALIDATION")
print("====================================")
print(f"Threshold: {THRESHOLD} seconds")
print(f"Results: {OUTPUT}")

if len(rows) != 24:
    raise SystemExit("Incomplete contract test campaign")

if any(
    row["http_and_time_result"] != "PASS"
    or row["http_code"] != row["expected_code"]
    or float(row["duration_seconds"]) >= THRESHOLD
    for row in rows
):
    raise SystemExit("CONTRACT VALIDATION FAILED")

print("ALL RESPONSE TIMES BELOW 5 SECONDS")
