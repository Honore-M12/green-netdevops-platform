# R3 - Network Laboratory

## Overview

This laboratory implements the full-mesh network topology
of the Green NetDevOps Platform using Containerlab
and FRRouting.

## Requirements

- Linux
- Docker Engine
- Containerlab 0.83.0 (tested version)

## Docker images

- quay.io/frrouting/frr:10.4.1
- alpine:3.22

## Current topology

| Link | Router | Interface | Network | Status |
|------|--------|-----------|---------|--------|
| LINK-S0 | r1 | eth1 | 10.50.1.0/30 | Protected |
| LINK-A0 | r1 | eth2 | 10.50.2.0/30 | Protected |
| LINK-A1 | r2 | eth1 | 10.50.3.0/30 | Controllable |
| LINK-A2 | r3 | eth1 | 10.50.4.0/30 | Controllable |
| Inter-router | r1-r2 | eth3-eth2 | 10.60.1.0/30 | Infrastructure |
| Inter-router | r1-r3 | eth4-eth2 | 10.60.2.0/30 | Infrastructure |
| Inter-router | r2-r3 | eth3-eth3 | 10.60.3.0/30 | Infrastructure |

## Deployment

From the repository root:

    cd network/containerlab
    sudo containerlab deploy -t mesh.clab.yml

## Inspection

    sudo containerlab inspect -t mesh.clab.yml
    sudo docker ps

## Connectivity tests

    sudo docker exec clab-green-r1 ping -c 3 10.60.1.2
    sudo docker exec clab-green-r1 ping -c 3 10.50.1.2
    sudo docker exec clab-green-r1 ping -c 3 10.50.2.2
    sudo docker exec clab-green-r2 ping -c 3 10.50.3.2

## Manual link control

Disable LINK-A1:

    sudo docker exec clab-green-r2 ip link set dev eth1 down

Verify interface state:

    sudo docker exec clab-green-r2 ip -br link show eth1

Enable LINK-A1:

    sudo docker exec clab-green-r2 ip link set dev eth1 up

Never disable LINK-S0 or LINK-A0.

## Cleanup

    sudo containerlab destroy -t mesh.clab.yml

## Current limitations

- Kubernetes nodes are simulated using Alpine containers.
- Only directly connected networks have been tested.
- k3d integration validated separately in E4 and E6.
- Kubernetes internal traffic remains on its Docker network.

## Full Mesh validation

From the repository root, run the connectivity tests.

    bash network/tests/test-mesh.sh

### Architecture

- 3 FRRouting routers.
- 4 Alpine endpoints.
- 3 inter-router links.
- 4 access links.
- 14 data-plane interfaces.

### Validation results

| Test | Result |
|------|--------|
| Reachable links | 7/7 |
| ICMP packets received | 21/21 |
| Packet loss | 0% |
| REST API controlled access links | 4/4 |
| Protected links | 2 |
| Controllable links | 2 |

The original topology.yaml is retained for reference.
Both topologies use the same laboratory name and must
not be deployed simultaneously.
