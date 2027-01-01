# R3 - Network Validation and Demonstration

## Overview

This directory contains automated validation scripts
for the Green NetDevOps network component.

## Requirements

- Running Containerlab mesh topology
- Docker Engine
- FRRouting
- Ansible
- Python 3.12
- FastAPI
- HTTPX
- Prometheus Client
- iPerf3 Docker image
- Non-interactive sudo access for laboratory commands

## Environment

Run the following commands from the repository root.

    source network/api/.venv/bin/activate

## Global diagnostic

    bash network/tests/check-platform.sh

The diagnostic performs 32 checks covering dependencies,
containers, FRRouting, API availability, exporter availability,
network connectivity and script syntax.

## Mesh connectivity

    bash network/tests/test-mesh.sh

Expected result is seven reachable links.

## API contract validation

    python network/tests/test-api-contract.py

The test performs 24 HTTP requests and verifies:

- API availability
- Link listing
- Individual link state
- Unknown identifiers
- Protected links
- Idempotent enable and disable
- Global reset
- Real interface state
- Response time below five seconds

The test temporarily modifies laboratory interfaces.
Run it outside active experiments.

## Latency analysis

    python network/tests/analyze-latency.py

The analysis calculates minimum, average, median,
95th percentile and maximum response time.

The percentile calculation uses the nearest-rank method.

## Platform startup

    bash network/scripts/start-platform.sh

If laboratory interfaces are missing, inspect the
environment before explicitly requesting redeployment.

    bash network/scripts/start-platform.sh --repair-mesh

Redeployment recreates the green mesh containers.

## Complete demonstration

    bash network/scripts/demo-r3.sh

The demonstration includes:

1. Platform diagnostic.
2. Containerlab topology inspection.
3. Network API verification.
4. Initial metrics collection.
5. UDP traffic generation.
6. Throughput measurement.
7. Idle link detection.
8. Interface shutdown and restoration.
9. Final mesh connectivity.
10. Final network state verification.

## Experimental results

| Test | Result |
|------|--------|
| Platform diagnostic | 32/32 |
| Network API unit tests | 12/12 |
| Exporter unit tests | 12/12 |
| Traffic checks | 8/8 |
| API contract requests | 24/24 |
| Mesh connectivity | 7/7 |
| Maximum API response time | 3.6992 s |
| Average API response time | 1.1186 s |
| API response time p95 | 3.4289 s |
| Demonstration duration | 95 s |
| Target throughput | 50 Mbit/s |
| Average measured throughput | 50.220 Mbit/s |

## Evidence

- results/api-contract.csv
- results/latency-summary.csv
- results/demo-results.csv

Runtime logs are stored in ~/r3-results/.

## Scope and limitations

Validation was performed on the isolated R3 laboratory.

The optimization decision was simulated locally.
The operational R4 decision engine, collective Prometheus
integration and energy savings remain to be validated.

The full-mesh endpoints represent Kubernetes nodes
using Alpine containers.

Real k3d integration was tested independently in E4 and E6.

The final backup video will be recorded after
collective integration and quantitative validation.

## Author

Amine Laghaout - R3 Network and Programmability
