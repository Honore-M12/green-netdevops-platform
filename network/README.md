# R3 — isolated FRR network laboratory

This implements the four contractual link identities and the full triangle
of FRRouting routers. Router-to-router OSPF exchanges reachability to the
four /30 endpoint links; endpoint containers use only a static 10.50.0.0/16
route through their attached router. The Kubernetes data plane still runs on
its original Docker/K3s network (contract D5). No host or production interface
is modified.

## Topology

| Link | Logical K3d node | Router interface | Subnet |
|---|---|---|---|
| LINK-S0 | k3d-green-server-0 | r1 eth1 | 10.50.1.0/30 |
| LINK-A0 | k3d-green-agent-0 | r1 eth2 | 10.50.2.0/30 |
| LINK-A1 | k3d-green-agent-1 | r2 eth1 | 10.50.3.0/30 |
| LINK-A2 | k3d-green-agent-2 | r3 eth1 | 10.50.4.0/30 |

The client containers have a `clab-green-net-` prefix and preserve the
logical node names; the actual K3d containers are never stopped by R3.
Three transit /30 networks are independent of the four measured links.

## Install and run

```bash
bash network/scripts/install-tools.sh
bash network/scripts/e4-probe.sh   # optional controlled E4 attachment/lifecycle test
bash network/up.sh
python3 -m unittest discover -s network/tests -p 'test_unit.py' -v
python3 network/tests/test_live.py
```

Containerlab 0.81.0 supports the native FRR kind; FRR
containerlab-10.7.1 starts OSPF with startup configs. E4 tests whether
attaching the route directly to a real disposable K3d agent preserves
the router-side veth while its Docker namespace is stopped. The E4
contract allows a lightweight endpoint per K3d node if direct attachment
fails. We use that architecture for the integrated lab: the router-side
interface and the proxy must remain available while the K3d container
is stopped, so the engine can enable/verify the link **before** restarting
that container. Record the actual E4 result, not a claimed result.

The control API binds 127.0.0.1:8080 by default. If another local service
uses that port (e.g. Jenkins), export
`NETWORK_API_URL=http://127.0.0.1:8180` before starting the platform,
the optimizer and tests. The separate metrics-only HTTP
endpoint binds the K3d Docker network gateway on 9108. It does not
accept link operations. Ansible playbooks use a fixed allow-list and verify
the real kernel interface. Protected links may be enabled/reset, never
disabled. HTTP 500 is returned if operations or verification fail.
The API has a bounded lock and subprocess timeout. If a command times out,
recheck the actual interface state before recovery.

The default E6 method is docker exec ip link set; if a real E6 test fails
because of FRR's interaction with the kernel, stop the network API and
run `NETWORK_LINK_CONTROL=vtysh bash network/up.sh` after inspecting
the lab state. This uses FRR shutdown/no shutdown, independently verifies
kernel state, and never silently reports success.

## Load

```bash
python3 network/scripts/traffic.py --once --fixed-bps 1000000
python3 network/scripts/traffic.py    # experiment: CPU-correlated bursts, Ctrl+C to stop
```

The load generator offers 100 kbit/s + 9.9 Mbit/s times measured node CPU
utilization on active links. Protected endpoints receive traffic on
distinct iperf3 ports, avoiding single-server contention. UDP is actual
traffic on the lab links, not simulated byte counters, and does not
represent application HTTP packets. Missing CPU or status data skips a
burst instead of guessing a value. This is a controlled workload proxy,
not a calibration of real switch-port electrical power.

Stop with `bash network/down.sh` only after stopping the optimizer and
traffic generator. The script destroys only the named containerlab
topology. No Kubernetes workloads are removed.

## Reference laboratory validation — 2026-12-30

- Containerlab 0.81.0 and FRRouting successfully deployed.
- Three routers with all six OSPF neighbor entries in Full state.
- Both protected links reject disable operations.
- LINK-A1 and LINK-A2 successfully disabled and restored.
- Repeated enable/disable operations verified as idempotent.
- Prometheus confirms the modeled 2 W reduction per disabled link.
- Actual UDP iperf3 traffic measured on all four links.
- Maximum observed API response time: 1.367 s.
- Observed total modeled power: 215.325 W.

Local environment adjustments:
- NETWORK_API_URL uses port 8180 because Jenkins occupies 8080.
- UFW permits TCP ports 8000, 9108 and 9109 only through the
  Green NetDevOps Docker bridge and its subnet.
- Bridge identity and gateway must be determined again after recreation.

E4 direct attachment succeeded and the router-side carrier survived
the k3d container stop. A direct-link failure was not demonstrated.
Independent network endpoints are retained to decouple network and
Kubernetes node lifecycles.
