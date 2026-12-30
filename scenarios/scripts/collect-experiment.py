"""Collect raw k6 points and historical Prometheus samples without inventing data."""

import csv
import json
import math
import os
import statistics
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

STEP = 15
REFERENCE = [("rise", 0, 300), ("peak", 300, 600), ("fall", 600, 900),
             ("low", 900, 1500), ("rise2", 1500, 1800)]
SUDDEN = [("low", 0, 720), ("sudden_peak", 720, 1020)]


def epoch(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def utc(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def p95(values):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * 0.95
    lower = int(position)
    return values[lower] + (values[min(lower + 1, len(values) - 1)] - values[lower]) * (
        position - lower
    )


def request_stats(requests):
    return {
        "requests": len(requests),
        "errors": sum(row[3] for row in requests),
        "error_rate_pct": 100 * sum(row[3] for row in requests) / len(requests) if requests else None,
        "p95_ms": p95([row[2] for row in requests]),
    }


def read_k6(path):
    starts, requests, drops = [], [], []
    http_count = iterations = 0
    with path.open() as stream:
        for line in stream:
            obj = json.loads(line)
            if obj.get("type") != "Point":
                continue
            name, data = obj["metric"], obj["data"]
            value = float(data["value"])
            if not math.isfinite(value):
                raise ValueError(f"Non-finite k6 point: {name}")
            if name == "profile_start_ms":
                starts.append(value / 1000)
            elif name == "http_req_duration":
                tags = data["tags"]
                service = tags.get("name")
                if service not in ("api", "web") or "status" not in tags or value < 0:
                    raise ValueError(f"Unexpected request tags or duration: {tags}")
                requests.append((epoch(data["time"]), service, value, str(tags["status"]) != "200"))
            elif name == "http_reqs":
                http_count += int(value)
            elif name == "iterations":
                iterations += int(value)
            elif name == "dropped_iterations":
                drops.append((epoch(data["time"]), int(value)))
    if len(starts) != 1:
        raise ValueError(f"Expected a single k6 start marker, found {len(starts)}")
    return starts[0], requests, drops, http_count, iterations


def fresh(metric):
    return f"({metric} and (time() - timestamp({metric}) <= 45))"


def queries():
    active = fresh("green_node_active")
    cpu = fresh("green_node_cpu_utilization")
    return {
        "power_w": fresh("green_total_power_watts"),
        "nodes_active": f"(sum({active}) and (count({active}) == 4))",
        "rapl_power_w": fresh("green_host_rapl_watts"),
        "cpu_utilization_pct": f"(100 * sum({cpu}) / sum({active})) and (count({active}) == 4) and (count({cpu}) == sum({active}))",
        "node_power_w": f"sum({fresh('green_node_power_watts')}) and (count({fresh('green_node_power_watts')}) == 4)",
        "network_power_w": fresh("green_network_power_watts"),
        "api_replicas": fresh('kube_deployment_status_replicas_available{namespace="apps",deployment="api",job="green-ksm"}'),
        "web_replicas": fresh('kube_deployment_status_replicas_available{namespace="apps",deployment="web",job="green-ksm"}'),
        "app_cpu_request_cores": f"sum({fresh('green_pod_cpu_request_cores{namespace="apps"}')})",
    }


def query_range(expression, start, duration, folder, metric):
    params = urllib.parse.urlencode({
        "query": expression, "start": f"{start + STEP:.3f}",
        "end": f"{start + duration:.3f}", "step": STEP,
    })
    base = os.getenv("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/api/v1/query_range?{params}", timeout=30) as response:
            result = json.load(response)
        (folder / f"prom-{metric}.json").write_text(json.dumps(result))
        if result["status"] != "success" or result["data"]["resultType"] != "matrix":
            raise ValueError("Prometheus did not return a matrix")
        series = result["data"]["result"]
        if len(series) != 1:
            return {}, f"Expected one cluster series, got {len(series)}"
        values = {}
        for stamp, raw in series[0]["values"]:
            index = round((stamp - start) / STEP)
            value = float(raw)
            if 1 <= index <= duration // STEP and math.isfinite(value):
                values[index] = value
        return values, "Missing or stale Prometheus sample"
    except (OSError, ValueError, KeyError) as exc:
        return {}, f"Prometheus query failed: {exc}"


def read_journal(meta, folder, start, end):
    events = []
    path = Path(os.getenv("DECISION_LOG", "engine/logs/decisions.jsonl"))
    with path.open() as file:
        for line in file:
            if line.strip():
                entry = json.loads(line)
                if entry.get("run_id") == meta["run_id"]:
                    stamp = epoch(entry["timestamp"])
                    if not start - 60 <= stamp <= end + 600:
                        raise ValueError("Run ID collision or unexpected journal timestamp")
                    events.append(entry)
    with (folder / "decisions.jsonl").open("w") as file:
        for entry in events:
            file.write(json.dumps(entry) + "\n")
    return events


def index_for(stamp, start, duration):
    # A request completing during gracefulStop is attributed to the last bucket.
    return min(duration // STEP, max(1, int((stamp - start) // STEP) + 1))


def write_csv(path, header, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def expected_iterations(profile, low, peak):
    """Integrate the predeclared offered arrival rate over the measured profile."""
    if profile == "reference":
        return round(3 * 300 * (low + peak) / 2 + 300 * peak + 600 * low)
    if profile == "sudden":
        return round(720 * low + (low + peak) / 2 + 299 * peak)
    raise ValueError(f"Unknown profile: {profile}")


def collect(folder):
    meta = json.loads((folder / "metadata.json").read_text())
    duration = meta["duration_s"]
    start, requests, drops, count, iterations = read_k6(folder / "raw.json")
    end = start + duration
    phases = SUDDEN if meta["profile"] == "sudden" else REFERENCE
    expected = expected_iterations(meta["profile"], meta["low_api_rps"], meta["peak_api_rps"])
    drop_count = sum(value for _, value in drops)
    count_by_service = {name: sum(row[1] == name for row in requests) for name in ("api", "web")}
    quality = {
        "expected_iterations": expected, "completed_iterations": iterations,
        "dropped_iterations": drop_count, "http_request_counter": count,
        "request_samples": len(requests), "request_samples_by_service": count_by_service,
        "complete_request_accounting": (
            count == len(requests) == 2 * iterations
            and all(value == iterations for value in count_by_service.values())
            and abs(iterations + drop_count - expected) <= 3
            and all(start - 2 <= row[0] <= end + 10 for row in requests)
        ),
    }
    events = read_journal(meta, folder, start, end)
    quality["journal_present"] = bool(events) if meta["scenario"] in ("C", "D") else not events
    actions = [entry for entry in events if entry.get("action") not in ("none", None)
               and entry.get("result") in ("success", "failed") and entry.get("dry_run") is False]
    successful = [entry for entry in actions if entry["result"] == "success"]
    drain_windows = []
    for entry in actions:
        if entry["action"] == "consolidate_node":
            transaction = entry.get("observed", {}).get("transaction", {})
            if "started_at" in transaction:
                drain_windows.append((float(transaction["started_at"]), epoch(entry["timestamp"])))
    quality["drain_windows_complete"] = len(drain_windows) == sum(
        entry["action"] == "consolidate_node" for entry in actions
    )
    quality["errors_during_consolidation"] = sum(
        row[3] and any(row[0] >= left and row[0] - row[2] / 1000 <= right
                       for left, right in drain_windows)
        for row in requests
    )

    grouped = defaultdict(list)
    for row in requests:
        grouped[index_for(row[0], start, duration)].append(row)
    dropped = defaultdict(int)
    for stamp, value in drops:
        dropped[index_for(stamp, start, duration)] += value
    action_counts = defaultdict(int)
    for entry in successful:
        stamp = epoch(entry["timestamp"])
        if start <= stamp <= end:
            action_counts[index_for(stamp, start, duration)] += 1

    samples, reasons = {}, {}
    for metric, expression in queries().items():
        samples[metric], reasons[metric] = query_range(expression, start, duration, folder, metric)
    units = {
        "power_w": "W", "rapl_power_w": "W", "nodes_active": "nodes",
        "cpu_utilization_pct": "%", "node_power_w": "W", "network_power_w": "W",
        "api_replicas": "replicas", "web_replicas": "replicas",
        "app_cpu_request_cores": "cores", "latency_p95_ms": "ms",
        "error_rate_pct": "%", "actions_count": "actions",
        "http_requests": "requests", "http_errors": "requests", "dropped_iterations": "iterations",
    }
    csv_rows, missing, bins = [], [], []
    for index in range(1, duration // STEP + 1):
        stamp = utc(start + index * STEP)
        phase = next(name for name, left, right in phases if left < index * STEP <= right)
        stats = request_stats(grouped[index])
        values = {name: sample.get(index) for name, sample in samples.items()}
        values.update({
            "latency_p95_ms": stats["p95_ms"], "error_rate_pct": stats["error_rate_pct"],
            "actions_count": action_counts[index] if quality["journal_present"] else None,
            "http_requests": stats["requests"], "http_errors": stats["errors"],
            "dropped_iterations": dropped[index],
        })
        bins.append({"index": index, "phase": phase, "timestamp_utc": stamp, **values})
        for metric, value in values.items():
            csv_rows.append([meta["run_id"], meta["scenario"], meta["git_revision"],
                             metric, value, units[metric], stamp])
            if value is None:
                missing.append([meta["run_id"], stamp, metric,
                                reasons.get(metric, "No request samples or journal evidence")])
    write_csv(folder / "metrics.csv",
              ["run_id", "scenario", "git_revision", "metric", "value", "unit", "timestamp_utc"], csv_rows)
    write_csv(folder / "missing.csv", ["run_id", "timestamp_utc", "metric", "reason"], missing)
    phase_stats = {}
    for name, left, right in [*phases, ("all", 0, duration)]:
        # Use completion timestamps; final graceful completions stay in the last phase.
        relevant = [row for row in requests if left <= max(0, min(duration - 1e-6, row[0] - start)) < right]
        phase_stats[name] = {service: request_stats([
            row for row in relevant if service == "all" or row[1] == service
        ]) for service in ("all", "api", "web")}
    final_minute = request_stats([row for row in requests if row[0] >= end - 60])
    summary = {
        "metadata": {**meta, "start_utc": utc(start), "end_utc": utc(end)},
        "quality": quality, "phases": phase_stats, "bins": bins,
        "actions": actions, "last_60s": final_minute,
    }
    (folder / "experiment-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"run": meta["run_id"], "quality": quality,
                      "all": phase_stats["all"],
                      "power_samples": len(samples["power_w"]),
                      "expected_samples": duration // STEP}, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: collect-experiment.py RUN_DIRECTORY")
    collect(Path(sys.argv[1]))
