"""Wrap the Prometheus rule source as a PrometheusRule CRD."""

import json
from pathlib import Path

source = Path(__file__).with_name("green-rules.json")
spec = json.loads(source.read_text())
print(json.dumps({
    "apiVersion": "monitoring.coreos.com/v1",
    "kind": "PrometheusRule",
    "metadata": {
        "name": "green-netdevops",
        "namespace": "monitoring",
        "labels": {"release": "kube-prometheus-stack"},
    },
    "spec": spec,
}))
