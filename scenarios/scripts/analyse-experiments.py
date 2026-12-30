"""Compare matched experiment repetitions and report evidence-based acceptance criteria."""

import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def verdict(status, detail):
    return {"status": status, "detail": detail}


def valid(data):
    quality = data["quality"]
    return (
        quality["complete_request_accounting"] and quality["dropped_iterations"] == 0
        and quality["journal_present"]
    )


def paired_power(left, right, phase=None):
    """Require 95% matched bins; never substitute zeros for absent values."""
    def points(data):
        return {row["index"]: row["power_w"] for row in data["bins"]
                if phase is None or row["phase"] == phase}
    first, second = points(left), points(right)
    total = len(first)
    if total != len(second) or total == 0 or set(first) != set(second):
        return None
    pairs = [(first[key], second[key]) for key in first
             if first[key] is not None and second[key] is not None]
    if len(pairs) < math.ceil(0.95 * total):
        return None
    return statistics.mean(x for x, _ in pairs), statistics.mean(y for _, y in pairs), len(pairs), total


def compare_power(left, right, threshold, phase=None):
    if not valid(left) or not valid(right):
        return verdict("INCONCLUSIVE", "Incomplete workload accounting, dropped iterations or journal")
    measured = paired_power(left, right, phase)
    if measured is None:
        return verdict("INCONCLUSIVE", "Less than 95% matched power samples")
    reference, candidate, matched, total = measured
    if reference <= 0:
        return verdict("INCONCLUSIVE", "Invalid reference power")
    gain = 100 * (reference - candidate) / reference
    passed = gain >= threshold if phase else gain > threshold
    return verdict("PASS" if passed else "FAIL",
                   f"{reference:.2f} -> {candidate:.2f} W; gain {gain:.2f}%; {matched}/{total} matched bins")


def ca2(a, c):
    if not valid(a) or not valid(c):
        return verdict("INCONCLUSIVE", "Workload accounting or journal invalid; see run quality")
    failures, missing = [], []
    for phase in ("rise", "peak", "fall", "low", "rise2"):
        # Report each service as well as the aggregate so the fast Web cannot hide API latency.
        for service in ("all", "api", "web"):
            baseline = a["phases"][phase][service]["p95_ms"]
            candidate = c["phases"][phase][service]["p95_ms"]
            if baseline is None or candidate is None or baseline <= 0:
                missing.append(f"{phase}/{service}")
            elif candidate > min(1000, baseline * 1.25):
                failures.append(f"{phase}/{service}: {baseline:.2f}->{candidate:.2f} ms")
    if failures:
        return verdict("FAIL", "; ".join(failures))
    if missing:
        return verdict("INCONCLUSIVE", "Missing latency: " + ", ".join(missing))
    return verdict("PASS", "All phases and both services satisfy +25% and <=1000 ms")


def ca3(a, c):
    if not valid(a) or not valid(c):
        return verdict("INCONCLUSIVE", "Workload accounting or journal invalid")
    ref, actual = a["phases"]["all"]["all"]["error_rate_pct"], c["phases"]["all"]["all"]["error_rate_pct"]
    if ref is None or actual is None:
        return verdict("INCONCLUSIVE", "Missing HTTP error data")
    errors = c["quality"]["errors_during_consolidation"]
    if actual > ref + 0.5 or errors:
        return verdict("FAIL", f"Overall error rate {ref:.3f}% -> {actual:.3f}%; {errors} errors overlapping consolidation")
    if not c["quality"]["drain_windows_complete"]:
        return verdict("INCONCLUSIVE", "Missing consolidation time bounds")
    return verdict("PASS", f"Overall error rate {ref:.3f}% -> {actual:.3f}%; no HTTP error overlapping consolidation")


def ca5(c):
    if not c["quality"]["journal_present"]:
        return verdict("INCONCLUSIVE", "Missing optimizer journal")
    down, cycles = set(), defaultdict(int)
    for action in sorted(c["actions"], key=lambda row: dt(row["timestamp"])):
        if action["result"] != "success":
            continue
        node = action["target"]
        if action["action"] == "consolidate_node":
            down.add(node)
        elif action["action"] == "restore_node" and node in down:
            cycles[node] += 1
            down.remove(node)
    return verdict("PASS" if max(cycles.values(), default=0) <= 1 else "FAIL",
                   f"Completed off/on cycles per node: {dict(cycles)}; stopped without restart: {sorted(down)}")


def dt(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def ca6(d):
    if not valid(d):
        return verdict("INCONCLUSIVE", "Sudden profile workload accounting or journal invalid")
    onset = dt(d["metadata"]["start_utc"]) + 720
    before = d["bins"][47]["nodes_active"]
    after = d["bins"][-1]["nodes_active"]
    if before is None or after is None:
        return verdict("INCONCLUSIVE", "Missing node count at transition or end")
    if before >= 4:
        return verdict("NOT_EVALUATED", "No stopped node before sudden peak")
    restored = [event for event in d["actions"]
                if event["action"] == "restore_node" and event["result"] == "success"
                and event.get("observed", {}).get("transaction", {}).get("started_at", 0) >= onset
                and dt(event["timestamp"]) <= onset + 300]
    tail = d["last_60s"]
    if not tail["requests"]:
        return verdict("INCONCLUSIVE", "No requests in last minute")
    passed = bool(restored) and after > before and tail["errors"] == 0
    return verdict("PASS" if passed else "FAIL",
                   f"Nodes {before:.0f}->{after:.0f}, restored {len(restored)}, "
                   f"last 60s errors {tail['errors']}/{tail['requests']}; "
                   f"peak errors {d['phases']['sudden_peak']['all']['errors']}")


def ca7(runs):
    orders = {
        "consolidate_node": ["cordon_verified", "drain_completed", "workloads_verified",
                             "link_down_verified", "docker_stop_verified", "final_state_verified"],
        "restore_node": ["cordon_verified", "link_up_verified", "docker_start_verified",
                         "node_ready_verified", "uncordon_verified", "final_state_verified"],
    }
    seen, problems = set(), []
    for data in runs:
        for row in data["actions"]:
            name = row["action"]
            if name not in orders:
                continue
            if row["result"] != "success":
                problems.append(f"{data['metadata']['run_id']}:{name}:{row['target']} failed")
                continue
            steps = row.get("observed", {}).get("steps", [])
            seen.add(name)
            try:
                indices = [steps.index(step) for step in orders[name]]
                if indices != sorted(indices):
                    raise ValueError("Incorrect step order")
            except ValueError:
                problems.append(f"{data['metadata']['run_id']}:{name}:{row['target']} invalid order")
    if problems:
        return verdict("FAIL", "; ".join(problems))
    if seen != set(orders):
        return verdict("NOT_EVALUATED", f"Only observed {sorted(seen)}")
    return verdict("PASS", "Journal proves evacuation before link-down and link-up before node start")


def load(folder):
    runs = {}
    for run in sorted(folder.glob("r*-*")):
        if not (run / "COMPLETE").exists():
            print(f"Skipping incomplete run: {run.name}", file=sys.stderr)
            continue
        data = json.loads((run / "experiment-summary.json").read_text())
        key = (data["metadata"]["repetition"], data["metadata"]["scenario"])
        if key in runs:
            raise ValueError(f"Duplicate experiment {key}")
        runs[key] = data
    if len({row["metadata"]["git_revision"] for row in runs.values()}) > 1:
        raise ValueError("Mixed Git revisions are not comparable")
    return runs


def analyse(folder):
    runs = load(folder)
    if not runs:
        sys.exit("No completed runs")
    by_rep = {}
    for repetition in (1, 2):
        a, b, c = (runs.get((repetition, name)) for name in ("A", "B", "C"))
        absent = verdict("NOT_EVALUATED", "Required comparison run missing")
        by_rep[repetition] = {
            "CA1": compare_power(a, c, 20, "low") if a and c else absent,
            "CA2": ca2(a, c) if a and c else absent,
            "CA3": ca3(a, c) if a and c else absent,
            "CA4": compare_power(b, c, 0) if b and c else absent,
            "CA5": ca5(c) if c else absent,
        }
    d = runs.get((1, "D"))
    special = {
        "CA6": ca6(d) if d else verdict("NOT_EVALUATED", "Run separate sudden-peak test D"),
        "CA7": ca7([row for (_, scenario), row in runs.items() if scenario in ("C", "D")]),
        "CA8": verdict("NOT_EVALUATED", "Clean make down/up requires a separate witnessed test"),
    }
    aggregate = {}
    for criterion in ("CA1", "CA2", "CA3", "CA4", "CA5"):
        states = [rep[criterion]["status"] for rep in by_rep.values()]
        aggregate[criterion] = "FAIL" if "FAIL" in states else (
            "PASS" if states == ["PASS", "PASS"] else "PENDING/INCONCLUSIVE")
    aggregate.update({key: value["status"] for key, value in special.items()})
    report = {
        "by_repetition": by_rep, "separate_tests": special, "aggregate": aggregate,
        "runs": {f"r{rep}-{scenario}": data["quality"] for (rep, scenario), data in runs.items()},
    }
    (folder / "acceptance.json").write_text(json.dumps(report, indent=2) + "\n")
    with (folder / "comparison.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["repetition", "scenario", "phase", "service", "requests", "errors",
                         "error_rate_pct", "p95_ms", "mean_model_power_w", "mean_rapl_w",
                         "power_samples", "rapl_samples", "expected_power_samples", "model_energy_wh",
                         "host_package_energy_wh", "dropped_iterations"])
        for (rep, scenario), data in sorted(runs.items()):
            for phase, services in data["phases"].items():
                selected = [row for row in data["bins"] if phase == "all" or row["phase"] == phase]
                powers = [row["power_w"] for row in selected if row["power_w"] is not None]
                rapl = [row["rapl_power_w"] for row in selected if row["rapl_power_w"] is not None]
                for service, stats in services.items():
                    writer.writerow([rep, scenario, phase, service, stats["requests"], stats["errors"],
                                     stats["error_rate_pct"], stats["p95_ms"],
                                     statistics.mean(powers) if powers else None,
                                     statistics.mean(rapl) if rapl else None,
                                     len(powers), len(rapl), len(selected),
                                     sum(powers) * 15 / 3600 if len(powers) == len(selected) else None,
                                     sum(rapl) * 15 / 3600 if len(rapl) == len(selected) else None,
                                     sum(row["dropped_iterations"] for row in selected)])
    lines = ["# Acceptance report", "", "| Criterion | Repetition 1 | Repetition 2 | Verdict |",
             "|---|---|---|---|"]
    for criterion, state in aggregate.items():
        first = by_rep[1].get(criterion, special.get(criterion))
        second = by_rep[2].get(criterion)
        clean = lambda value: value.replace("|", "/")
        cell1 = clean(f"{first['status']}: {first['detail']}")
        cell2 = clean(f"{second['status']}: {second['detail']}") if second else "Separate test"
        lines.append(f"| {criterion} | {cell1} | {cell2} | {state} |")
    lines += ["", "## Run quality", "", "| Run | Completed iterations | Dropped | Complete accounting |",
              "|---|---:|---:|---|"]
    for run, quality in report["runs"].items():
        lines.append(f"| {run} | {quality['completed_iterations']} | "
                     f"{quality['dropped_iterations']} | {quality['complete_request_accounting']} |")
    lines += ["", "Missing metrics are not replaced by zero. Model power and physical RAPL are distinct.",
              "An HTTP error overlapping consolidation is a conservative failure indicator, not proof of causation.",
              "PASS for the comparative criteria requires both repetitions to pass."]
    (folder / "acceptance.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: analyse-experiments.py GROUP_DIRECTORY")
    analyse(Path(sys.argv[1]))
