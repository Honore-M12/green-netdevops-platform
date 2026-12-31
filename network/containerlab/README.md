# R3 - Network Laboratory

## Overview

This laboratory implements the initial network topology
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
| Inter-router | r1-r2 | eth3-eth2 | 10.60.1.0/30 | Infrastructure |

## Deployment

From the repository root:

    cd network/containerlab
    sudo containerlab deploy -t topology.yaml

## Inspection

    sudo containerlab inspect -t topology.yaml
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

    sudo containerlab destroy -t topology.yaml

## Current limitations

- Kubernetes nodes are simulated using Alpine containers.
- Only directly connected networks have been tested.
- Integration with k3d is pending.
- Router r3 and LINK-A2 will be added later.
- Kubernetes internal traffic remains on its Docker network.
