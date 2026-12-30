import importlib.util
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts"


def import_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


collect = import_script("collect-experiment")
analyse = import_script("analyse-experiments")


def data(power):
    phase = {service: {"p95_ms": 100, "error_rate_pct": 0} for service in ("all", "api", "web")}
    return {
        "quality": {"complete_request_accounting": True, "dropped_iterations": 0,
                    "journal_present": True, "errors_during_consolidation": 0,
                    "drain_windows_complete": True},
        "phases": {name: {key: dict(v) for key, v in phase.items()}
                   for name in ("rise", "peak", "fall", "low", "rise2", "all")},
        "bins": [{"index": i, "phase": "low", "power_w": power} for i in range(1, 41)],
        "actions": [],
        "metadata": {"run_id": "test"},
    }


class ExperimentTests(unittest.TestCase):
    def test_raw_points_and_status(self):
        marker = {"metric": "profile_start_ms", "type": "Point", "data": {"value": 1760000000000}}
        def point(metric, val, tags=None):
            return {"metric": metric, "type": "Point",
                    "data": {"time": "2025-10-09T08:53:21.000000000Z",
                             "value": val, "tags": tags or {}}}
        points = [marker, point("http_req_duration", 125, {"name": "api", "status": "200"}),
                  point("http_req_duration", 500, {"name": "web", "status": "0"}),
                  point("http_reqs", 1), point("http_reqs", 1), point("iterations", 1),
                  point("dropped_iterations", 2)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "raw.json"
            path.write_text("\n".join(json.dumps(x) for x in points))
            start, rows, drops, count, iterations = collect.read_k6(path)
        self.assertEqual(start, 1760000000)
        self.assertEqual(count, 2)
        self.assertEqual(iterations, 1)
        self.assertEqual(collect.request_stats(rows)["errors"], 1)
        self.assertEqual(sum(x[1] for x in drops), 2)

    def test_expected_offer(self):
        self.assertEqual(collect.expected_iterations("reference", 4, 45), 37950)
        self.assertEqual(collect.expected_iterations("sudden", 4, 45), 16360)

    def test_p95_from_raw(self):
        self.assertEqual(collect.p95([10, 20, 30]), 29)
        self.assertIsNone(collect.p95([]))

    def test_paired_power_missing_coverage(self):
        a, c = data(200), data(150)
        c["bins"][0]["power_w"] = None
        self.assertEqual(analyse.compare_power(a, c, 20, "low")["status"], "PASS")
        c["bins"][1]["power_w"] = c["bins"][2]["power_w"] = None
        self.assertEqual(analyse.compare_power(a, c, 20, "low")["status"], "INCONCLUSIVE")

    def test_dropped_workload_not_claimed_as_savings(self):
        a, c = data(200), data(100)
        c["quality"]["dropped_iterations"] = 5
        self.assertEqual(analyse.compare_power(a, c, 20, "low")["status"], "INCONCLUSIVE")

    def test_api_latency_not_hidden_by_web(self):
        a, c = data(200), data(150)
        c["phases"]["peak"]["api"]["p95_ms"] = 130
        self.assertEqual(analyse.ca2(a, c)["status"], "FAIL")

    def test_overlap_fails_conservatively(self):
        a, c = data(200), data(150)
        c["quality"]["errors_during_consolidation"] = 1
        self.assertEqual(analyse.ca3(a, c)["status"], "FAIL")

    def test_action_order(self):
        c = data(150)
        c["actions"] = [
            {"action": "consolidate_node", "target": "A2", "result": "success",
             "observed": {"steps": ["cordon_verified", "drain_completed", "workloads_verified",
                                    "link_down_verified", "docker_stop_verified", "final_state_verified"]}},
            {"action": "restore_node", "target": "A2", "result": "success",
             "observed": {"steps": ["cordon_verified", "link_up_verified", "docker_start_verified",
                                    "node_ready_verified", "uncordon_verified", "final_state_verified"]}},
        ]
        self.assertEqual(analyse.ca7([c])["status"], "PASS")
        c["actions"][1]["observed"]["steps"].reverse()
        self.assertEqual(analyse.ca7([c])["status"], "FAIL")

    def test_full_collection_with_missing_prometheus_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = {"run_id": "fixture", "scenario": "A", "profile": "reference",
                    "git_revision": "abc", "duration_s": 1800, "repetition": 1,
                    "low_api_rps": 4, "peak_api_rps": 45}
            (folder / "metadata.json").write_text(json.dumps(meta))
            rows = [(1760000001, "api", 100, False), (1760000001, "web", 2, False)]
            with patch.object(collect, "read_k6", return_value=(1760000000, rows, [], 2, 1)), \
                    patch.object(collect, "read_journal", return_value=[]), \
                    patch.object(collect, "query_range", return_value=({}, "missing")):
                collect.collect(folder)
            summary = json.loads((folder / "experiment-summary.json").read_text())
            self.assertEqual(len(summary["bins"]), 120)
            self.assertIsNone(summary["bins"][0]["power_w"])
            self.assertEqual(summary["phases"]["all"]["all"]["requests"], 2)
            self.assertFalse(summary["quality"]["complete_request_accounting"])
            self.assertIn("power_w,missing", (folder / "missing.csv").read_text())

    def test_graceful_completion_bucket(self):
        self.assertEqual(collect.index_for(1903, 100, 1800), 120)


if __name__ == "__main__":
    unittest.main()
