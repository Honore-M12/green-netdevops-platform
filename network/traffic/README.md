# Green NetDevOps - Network Traffic Generator

## Overview

This module generates controlled UDP traffic using iPerf3
and Docker to simulate different network load scenarios.

It provides a command-line interface for R2 scenarios
and supports monitoring through the R3 Prometheus exporter.

## Architecture

- iPerf3 3.19.1
- Alpine Linux 3.22
- Docker
- Containerlab
- FRRouting
- Bash
- Python
- Prometheus Client

The iPerf3 client and server share the network namespaces
of the existing laboratory containers.

No additional public network ports are required.

## Network mapping

| Link | Router | Endpoint | Port |
|------|--------|----------|------|
| LINK-S0 | r1 | server-0 | 5201 |
| LINK-A0 | r1 | agent-0 | 5202 |
| LINK-A1 | r2 | agent-1 | 5203 |
| LINK-A2 | r3 | agent-2 | 5204 |

## Requirements

- Running full-mesh Containerlab topology.
- Docker available through non-interactive sudo.
- Bash and Python 3.
- Prometheus Client for automated validation.
- Running network exporter on localhost port 9108.

## Build

    cd network/traffic
    sudo docker build -t green-iperf3:1.0 .
    chmod +x traffic.sh load.sh

## Traffic management

Start a 10 Mbit/s UDP flow for 60 seconds.

    ./traffic.sh start LINK-A2 10 60

Check traffic status.

    ./traffic.sh status LINK-A2

Stop traffic.

    ./traffic.sh stop LINK-A2

## Percentage-based load control

    ./load.sh LINK-A2 25 60
    ./load.sh LINK-A2 50 60
    ./load.sh LINK-A2 75 60
    ./load.sh LINK-A2 0

Default maximum throughput is 100 Mbit/s.

The maximum throughput can be configured.

    MAX_MBPS=80 ./load.sh LINK-A2 50 60

This example generates 40 Mbit/s.

## Input validation

- Load between 0 and 100 percent.
- Traffic rate between 1 and 100 Mbit/s.
- Duration between 1 and 3600 seconds.
- Known network identifiers only.
- Zero percent stops traffic.

Changing the load restarts the corresponding iPerf3 flow.

## Automated validation

Activate the Python environment containing prometheus-client.

    source ../api/.venv/bin/activate
    python -u test-traffic.py

Four scenarios are executed automatically.

- LOW
- MEDIUM
- HIGH
- SIMULTANEOUS

Each scenario collects three throughput measurements
and uses the median for validation.

Active traffic tolerance is 10 percent.
Idle traffic threshold is 0.1 Mbit/s.

## Experimental results

| Scenario | Link | Target Mbps | Measured Mbps |
|----------|------|-------------|---------------|
| LOW | LINK-A2 | 10 | 10.049 |
| MEDIUM | LINK-A2 | 50 | 50.229 |
| HIGH | LINK-A2 | 80 | 80.349 |
| SIMULTANEOUS | LINK-A1 | 20 | 20.078 |
| SIMULTANEOUS | LINK-A2 | 40 | 40.176 |

All eight automated checks passed.

## Percentage-based validation

| Load | Target Mbps | Measured Mbps |
|------|-------------|---------------|
| 25% | 25 | 25.116 |
| 75% | 75 | 75.342 |
| 0% | Stop | Stopped |

## Results

Experimental measurements are stored in

    results/traffic-results.csv

New automated test runs generate

    ~/traffic-results.csv

## Integration with R2

R2 scenarios can invoke load.sh to control laboratory
traffic according to the selected workload level.

The scenario controller must provide the load percentage.

## Limitations

- Synthetic laboratory traffic.
- Kubernetes application traffic remains separate.
- The default capacity is an experimental parameter.
- Load changes temporarily interrupt the generated flow.
- Integration with collective workloads remains pending.

## Author

Amine Laghaout - R3 Network and Programmability
