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

## Automatic CPU and network traffic correlation

### Objective

Validate automatic adaptation of laboratory UDP traffic
according to measured Kubernetes CPU consumption.

### Experimental environment

- Kubernetes cluster: e4-test
- CPU source: Kubernetes Metrics Server
- CPU capacity: 2 cores per experimental node
- Experimental node: k3d-e4-test-agent-0
- Experimental network link: LINK-A2
- Maximum traffic rate: 100 Mbit/s
- Controller sleep interval: 20 seconds
- Prometheus scrape interval: 15 seconds
- Workload CPU limit: 300m

### Implementation

The controller reads CPU consumption through the
Kubernetes Metrics API and normalizes it against
the CPU capacity of the experimental node.

The resulting percentage determines the requested
iPerf3 UDP traffic rate.

A two-percentage-point variation threshold limits
unnecessary traffic restarts.

CPU loads of 1 percent or less stop traffic.

### Execution

From the repository root:

    source network/api/.venv/bin/activate
    export KUBECONFIG="$HOME/.kube/e4-test.yaml"
    bash network/tests/e4/automatic-correlation.sh

### Experimental results

| Indicator | Result |
|-----------|--------|
| Completed cycles | 8/8 |
| Stable CPU load | 16% |
| Requested throughput | 16 Mbit/s |
| Stable measured throughput | 16.072 Mbit/s |
| Relative deviation at cycle 5 | 0.45% |
| Final throughput | 0 Mbit/s |
| Operational links after test | 4/4 |

Detailed measurements are available in
results/cpu-traffic-correlation.csv.

### Limitations

Measurements may reflect previous traffic levels
during transitions due to asynchronous sampling.

The E4 node and LINK-A2 association is experimental.

The shared platform must use the contractual
green_node_cpu_utilization metric provided by R2.

The collective environment uses a different CPU
capacity model based on a one-core Docker limit.
