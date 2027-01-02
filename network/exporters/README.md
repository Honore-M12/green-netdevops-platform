# Green NetDevOps - Prometheus Network Exporter

## Overview

The network exporter collects real interface statistics
from FRRouting containers deployed with Containerlab.

It exposes network metrics in Prometheus exposition format.

## Architecture

- Python 3.12
- FastAPI
- Uvicorn
- Prometheus Client
- Docker
- FRRouting
- Containerlab
- PyYAML

## Installation

From the repository root, run

    cd network/exporters
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt

The exporter requires non-interactive sudo permission
for the Docker commands used during collection.

## Start the exporter

    python -m uvicorn network_metrics:app --host 127.0.0.1 --port 9108

## Endpoints

| Endpoint | Description |
|----------|-------------|
| GET /health | Exporter availability |
| GET /metrics | Prometheus metrics |

## Metrics

| Metric | Type | Unit |
|--------|------|------|
| network_interface_status | Gauge | 1 UP / 0 DOWN |
| network_interface_bytes_per_second | Gauge | Bytes per second |

## Labels

- link_id
- router
- interface
- node

## Network mapping

| Link | Router | Interface | Protected |
|------|--------|-----------|-----------|
| LINK-S0 | r1 | eth1 | Yes |
| LINK-A0 | r1 | eth2 | Yes |
| LINK-A1 | r2 | eth1 | No |
| LINK-A2 | r3 | eth1 | No |

The network configuration is shared with Ansible
through ../playbooks/vars/links.yml.

## Throughput calculation

Throughput = (RX delta + TX delta) / elapsed time

The exporter uses a monotonic clock.

The first collection initializes the counters.
Subsequent collections provide throughput values.

Counter resets invalidate the affected rate sample.

## Error handling

- Docker execution timeout.
- Invalid interface state detection.
- HTTP 503 when collection fails.
- Thread-safe metric collection.

## Unit tests

    python -m pip install pytest
    python -m pytest tests/ -v

## Integration test

The network API and exporter must both be running.

    bash test-integration.sh

The integration test temporarily disables LINK-A2,
checks the exported metrics, verifies connectivity
on the remaining links and restores LINK-A2.

## Validation results

| Test | Result |
|------|--------|
| Monitored interfaces | 4/4 |
| DOWN state detection | PASS |
| UP state detection | PASS |
| Remaining links connectivity | PASS |
| Connectivity restoration | PASS |
| Integration test | PASS |

## Current limitations

- Localhost exposure only.
- External Prometheus integration pending.
- Kubernetes endpoints simulated by Alpine containers.
- Throughput depends on the collection interval.

## Author

Amine Laghaout - R3 Network and Programmability
