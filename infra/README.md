# R1 — infrastructure delivery

Contract v1.2: k3d green, 1 server and 3 agents, 1 CPU / 2 GiB per node,
protected server-0 and agent-0, dedicated kubeconfig, host-only port mappings.
K3s is pinned to the reference workstation's v1.35.5-k3s1.
Use kubectl 1.34–1.36, Docker, k3d, Python 3 and Bash.

## R1 standalone workflow

```bash
make up-infra
make test-infra
make test-node-cycle
make reset-infra
```

The node-cycle test intentionally stops and restores agent-2. Only run before
R3 integration or after deliberately isolating the network experiment; it does
not operate on lab links. It measures drain, stop, NotReady and fresh Ready.
The test refuses to run concurrently with the optimizer. Never delete an
optimizer journal or pending transaction as part of reset.

`make reset-infra` is for standalone R1 work; once R3 is connected, use
`make reset` to restore links before containers. Database data is retained.
For independent runs, R2 must initialize the same pgbench dataset and load
parameters before each run. Label pgbench Jobs app=pgbench.

The API measures per-thread CPU time, not sleeping. The web/API deployments
spread replicas preferentially and allow one unavailable during rolling updates.
The PDB protects at least one ready replica. PostgreSQL uses persistent storage
on a protected node; generated credentials live in a Kubernetes Secret.
The batch job is suspended by default.

Kubernetes can report the underlying host CPU capacity. Docker limits are
authoritative for the energy model; no scheduler capacity approximation is
presented as physical capacity. Initial CPU requests total 3.5 cores, so the
consolidation rule cannot trigger until eligible workloads are rightsized.
K3s system deployments are pinned to protected nodes; namespace monitoring
must follow the same policy. Traefik and ServiceLB are disabled because the
lab uses host NodePort mappings.

## Remaining integration gates

- E1: confirm actual web/API ports, then monitoring ports, and pod-to-host
  reachability; use contract fallback only after an observed failure.
- E5: measure the node lifecycle and adjust the configured timeout if needed.
- R2/R3 startup/shutdown hooks, final CI/CD and full scenario automation.
- Do not claim validation before the actual workstation tests pass.
