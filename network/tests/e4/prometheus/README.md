# R3 - Kubernetes Prometheus Integration

## Objective

Validate network metrics collection from a Kubernetes
cluster using the monitoring target defined by R2.

## Architecture

- Kubernetes cluster: e4-test
- Namespace: r3-monitoring-test
- Prometheus: 3.17.0
- Network exporter: 127.0.0.1:9108
- Metrics gateway: 172.18.0.1:9108
- Scrape target: host.k3d.internal:9108
- Scrape interval: 15 seconds
- Scrape timeout: 10 seconds

## Prerequisites

- Running Containerlab mesh topology
- Running k3d e4-test cluster
- Docker
- kubectl
- Python virtual environment with HTTPX
- Network API and exporter dependencies

## Network startup

From the repository root:

    export KUBECONFIG="$HOME/.kube/e4-test.yaml"
    export R3_K3D_NETWORK="k3d-e4-test"
    bash network/up.sh

## DNS configuration

The experimental CoreDNS configuration maps
host.k3d.internal to 172.18.0.1.

Verify the Docker gateway before applying this
configuration to another environment.

    kubectl --context k3d-e4-test apply -f network/tests/e4/dns/coredns-custom.yaml

    kubectl --context k3d-e4-test -n kube-system rollout restart deployment/coredns

## Prometheus deployment

    kubectl --context k3d-e4-test create namespace r3-monitoring-test

    kubectl --context k3d-e4-test apply -f network/tests/e4/prometheus/prometheus-config.yaml

    kubectl --context k3d-e4-test apply -f network/tests/e4/prometheus/prometheus-deployment.yaml

## PromQL queries

Target availability:

    up{job="green-network"}

Active interfaces:

    sum(network_interface_status{job="green-network"})

Throughput in Mbit/s:

    network_interface_bytes_per_second{job="green-network"} * 8 / 1000000

State transitions:

    changes(network_interface_status{job="green-network",link_id="LINK-A2"}[5m])

## Experimental results

| Indicator | Result |
|-----------|--------|
| Monitored links | 4/4 |
| Traffic target | 50 Mbit/s |
| Average measured throughput | 50.221 Mbit/s |
| Relative deviation | 0.442% |
| Detected state transitions | 2 |
| Packet loss after recovery | 0% |

## Security and isolation

The control API remains bound to localhost.
The gateway exposes the metrics endpoint through
the selected Docker bridge address.

No additional AWS public port is required.

## Limitations

Validation performed on the independent E4 cluster.

The Prometheus deployment uses temporary storage.

Shared platform integration and R2 dashboard
validation remain pending.

## Author

Amine Laghaout - R3 Network and Programmability
