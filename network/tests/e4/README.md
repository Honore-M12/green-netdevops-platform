# E4 and E6 - Kubernetes Network Integration

## Objective

Validate connectivity between a real Kubernetes node
and a Containerlab FRRouting router.

## Environment

- Ubuntu 24.04
- Docker
- Containerlab 0.83.0
- FRRouting 10.4.1
- k3d 5.9.0
- Kubernetes 1.35.5

## Architecture

| Component | Interface | Address |
|-----------|-----------|---------|
| FRR router | eth1 | 10.254.40.1/30 |
| Kubernetes agent | e4lab0 | 10.254.40.2/30 |
| Kubernetes agent | eth0 | 172.18.0.3/16 |
| Kubernetes server | eth0 | 172.18.0.2/16 |

Docker management addresses are environment-dependent.

## E4 - External container integration

The Kubernetes agent is attached to an FRRouting
router using the Containerlab ext-container kind.

The Kubernetes network remains independent from
the additional laboratory interface.

### Deployment

Requires a running k3d cluster named e4-test with
one server and one agent.

    sudo containerlab deploy -t e4.clab.yml
    bash configure-agent.sh

### Validation results

- External container integration successful.
- Bidirectional connectivity established.
- 20 ICMP packets transmitted and received.
- Zero packet loss.
- Kubernetes nodes remained Ready.

## E6 - Interface control

The router interface was administratively disabled
using the Linux ip link command.

FRRouting confirmed the interface state through vtysh.

### Observed results

| Test | Result |
|------|--------|
| Initial interface | UP |
| Disabled interface | DOWN |
| Laboratory connectivity | Interrupted |
| Kubernetes nodes after 60 seconds | 2/2 Ready |
| System pods | 3/3 Running |
| Pod restarts | 0 |
| Main network packet loss | 0% |
| Restored interface | UP |
| Restored connectivity | 0% loss |
| Router to agent average RTT | 0.069 ms |
| Agent to router average RTT | 0.050 ms |

## Conclusion

The dedicated laboratory link can be disabled and
restored independently of the Kubernetes management
network in the tested environment.

This validates the network control mechanism required
for subsequent energy optimization experiments.

Actual physical energy savings have not been measured.

## Author

Amine Laghaout - R3 Network and Programmability
