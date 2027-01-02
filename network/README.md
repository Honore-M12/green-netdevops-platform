# Green NetDevOps Platform - Network Component

## Author

Amine Laghaout — R3 Network and Programmability

ENSA Marrakech — RSSP

## 1. Overview

The network component provides programmable network
infrastructure, interface management, traffic generation
and network monitoring for the Green NetDevOps Platform.

It integrates with the Kubernetes infrastructure,
Prometheus monitoring stack and optimization engine.

## 2. Technologies

- Python 3.12
- Docker
- Containerlab
- FRRouting
- Ansible
- FastAPI
- Uvicorn
- Prometheus
- iPerf3
- Kubernetes and k3d
- Pytest

## 3. Architecture

The main laboratory contains three FRRouting routers
interconnected in a full-mesh topology.

Four Alpine containers represent the network endpoints
associated with Kubernetes nodes.

The Kubernetes internal network remains independent
from the experimental data-plane network.

### Network mapping

| Link | Router | Interface | Subnet | Protected |
|------|--------|-----------|--------|-----------|
| LINK-S0 | r1 | eth1 | 10.50.1.0/30 | Yes |
| LINK-A0 | r1 | eth2 | 10.50.2.0/30 | Yes |
| LINK-A1 | r2 | eth1 | 10.50.3.0/30 | No |
| LINK-A2 | r3 | eth1 | 10.50.4.0/30 | No |

### Router interconnections

| Connection | Subnet |
|------------|--------|
| R1-R2 | 10.60.1.0/30 |
| R1-R3 | 10.60.2.0/30 |
| R2-R3 | 10.60.3.0/30 |

## 4. Directory structure

| Directory | Purpose |
|-----------|---------|
| api/ | REST network control API |
| containerlab/ | Network topology and FRR configurations |
| playbooks/ | Ansible automation |
| exporters/ | Prometheus exporter and gateway |
| traffic/ | Programmable traffic generator |
| scripts/ | Startup, recovery and demonstration |
| tests/ | Integration and validation experiments |

## 5. System prerequisites

The reference environment is Ubuntu 24.04.

Install the following prerequisites before running
the installation script.

- Python 3.12 with venv support
- Docker Engine
- Containerlab
- Ansible with ansible.posix
- curl and iproute2
- Non-interactive sudo access for required operations

The API expects ansible-playbook at /usr/bin/ansible-playbook.

Kubernetes experiments additionally require k3d,
kubectl and a configured Kubernetes context.

## 6. Installation

Run all commands from the repository root.

Create missing Python environment and iPerf3 image:

    bash network/install.sh --install

Validate the existing installation:

    bash network/install.sh --check

Test dependency installation in a temporary environment:

    bash network/install.sh --fresh

The fresh validation preserves the existing Python environment.
It requires an existing iPerf3 image.

## 7. Startup

### Standalone network laboratory

    bash network/up.sh

### Independent E4 environment

    export KUBECONFIG="$HOME/.kube/e4-test.yaml"
    export R3_K3D_NETWORK="k3d-e4-test"
    bash network/up.sh

### Shared platform

The infrastructure team must create the green cluster first.

    unset R3_K3D_NETWORK
    export K3D_CLUSTER_NAME=green
    bash network/up.sh

The network gateway is detected from the corresponding
Docker network.

The current implementation expects a Docker gateway
within the 172.16.0.0/12 private address range.

## 8. Shutdown

Stop all active traffic experiments before shutdown.

    bash network/down.sh

The shutdown procedure verifies managed process identities
and preserves pre-existing network laboratories.

## 9. Recovery after host restart

Docker containers may restart without their laboratory
interfaces after a host reboot.

Inspect the running laboratory before recovery.

    sudo -n containerlab inspect --all

Restore the main mesh when interfaces are missing:

    bash network/scripts/start-platform.sh --repair-mesh

This operation redeploys the main Containerlab topology.

The independent E4 laboratory has its own recovery procedure.

    cd network/tests/e4
    sudo -n containerlab redeploy -t e4.clab.yml --keep-mgmt-net
    bash configure-agent.sh

## 10. Network REST API

Base URL: http://127.0.0.1:8080

| Method | Endpoint | Function |
|--------|----------|----------|
| GET | /health | API availability |
| GET | /links | List network links |
| GET | /links/{link_id} | Read interface status |
| POST | /links/{link_id}/disable | Disable interface |
| POST | /links/{link_id}/enable | Enable interface |
| POST | /links/reset | Restore all links |

### HTTP responses

- 200: Successful operation
- 403: Protected link
- 404: Unknown link identifier
- 500: Network execution failure

### Example

    curl http://127.0.0.1:8080/links

    curl -X POST http://127.0.0.1:8080/links/LINK-A2/disable

    curl -X POST http://127.0.0.1:8080/links/LINK-A2/enable

    curl -X POST http://127.0.0.1:8080/links/reset

Swagger documentation:

    http://127.0.0.1:8080/docs

## 11. Prometheus monitoring

Local exporter:

    http://127.0.0.1:9108/metrics

Kubernetes monitoring target:

    host.k3d.internal:9108

### Exported metrics

- network_interface_status
- network_interface_bytes_per_second

### Labels

- link_id
- router
- interface
- node

### PromQL examples

Active network links:

    sum(network_interface_status{job="green-network"})

Throughput in Mbit/s:

    network_interface_bytes_per_second{job="green-network"} * 8 / 1000000

## 12. Traffic generation

Generate UDP traffic at 50 Mbit/s for 60 seconds:

    bash network/traffic/traffic.sh start LINK-A2 50 60

Check traffic:

    bash network/traffic/traffic.sh status LINK-A2

Stop traffic:

    bash network/traffic/traffic.sh stop LINK-A2

Percentage-based traffic control:

    bash network/traffic/load.sh LINK-A2 25 60

CPU-based simulation:

    source network/api/.venv/bin/activate
    python network/traffic/cpu-load.py LINK-A2 --simulate 0.50

## 13. Validation

Global diagnostic:

    bash network/tests/check-platform.sh

Network connectivity:

    bash network/tests/test-mesh.sh

API and exporter unit tests:

    bash network/install.sh --check

API contract validation:

    source network/api/.venv/bin/activate
    python network/tests/test-api-contract.py

The API contract test temporarily changes laboratory
interface states.

## 14. Experimental results

| Experiment | Result |
|------------|--------|
| Global diagnostic | 32/32 |
| Network connectivity | 7/7 |
| API unit tests | 12/12 |
| Exporter unit tests | 12/12 |
| API contract requests | 24/24 |
| Maximum observed API latency | 3.6992 s |
| Traffic validation checks | 8/8 |
| Prometheus monitored links | 4/4 |
| Requested throughput | 50 Mbit/s |
| Average measured throughput | 50.221 Mbit/s |
| Relative deviation | 0.442% |
| Automatic CPU correlation cycles | 8/8 |

## 15. Integration responsibilities

### R1 - Infrastructure

- Kubernetes cluster availability
- Collective startup and shutdown
- Node lifecycle management

### R2 - Monitoring

- Prometheus collection
- Grafana dashboards
- CPU utilization recording rules
- Network power estimation

### R3 - Network

- Laboratory topology
- Programmable network interfaces
- REST API
- Network metrics
- Traffic generation

### R4 - Optimization

- Network API client
- Optimization decisions
- Consolidation and restoration operations

## 16. Safety and limitations

- The network API listens on localhost.
- Protected links cannot be disabled through the API.
- The monitoring gateway provides metrics only.
- Laboratory traffic remains separate from Kubernetes
  internal network traffic.
- CPU correlation was experimentally demonstrated on E4.
- Collective deployment and end-to-end validation remain
  pending on the shared infrastructure.

## 17. Additional documentation

- [Network API](api/README.md)
- [Containerlab](containerlab/README.md)
- [Ansible](playbooks/README.md)
- [Exporter](exporters/README.md)
- [Traffic generation](traffic/README.md)
- [Integration tests](tests/README.md)
- [E4 experiments](tests/e4/README.md)
- [Prometheus experiments](tests/e4/prometheus/README.md)
