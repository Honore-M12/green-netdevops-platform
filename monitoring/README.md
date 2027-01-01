# R2 — Monitoring and energy accounting

## Deployment

Prerequisites: R1 cluster working, Helm, Python 3, curl, kubectl, and contractual kubeconfig.
Install with `bash monitoring/up.sh`. This pins kube-prometheus-stack 82.0.0
and installs the recording rules and Grafana dashboard. It runs the real
metric validator automatically. No R3 or optimizer process is required yet.

Prometheus: http://127.0.0.1:9090
Grafana: http://127.0.0.1:3000. Get the randomly generated initial password
from the Grafana Helm secret (do not commit it):

```bash
kubectl -n monitoring get secret -l app.kubernetes.io/name=grafana
# Substitute the actual Grafana Secret name from that command.
kubectl -n monitoring get secret <grafana-secret> -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

`python3 monitoring/tests/check_live.py` checks live availability, unique
label identities, ranges, source freshness, current Kubernetes CPU requests
and pod placement. It also checks total power when R3 becomes available.

## Measurement choices

* Dedicated 15 s cAdvisor and kube-state-metrics scrape jobs avoid duplicate
  series and provide explicit node labels. cAdvisor node discovery accesses
  authenticated kubelet HTTPS; self-signed TLS verification is disabled only
  inside this isolated lab. KSM uses its ClusterIP DNS service.
* All application metrics retain namespace, pod and node. Pending
  unscheduled and terminal pods are not counted as scheduled demand.
* For a stopped node, modeled node power is zero only when Kubernetes Ready
  is false. Missing CPU on a Ready node makes its power absent.
* Network model needs four valid link states from a dedicated exporter on
  the host Docker bridge, port 9108; total is absent until all four node
  power values and network power exist. No artificial zero default.
* Node power: 50 + 100 × CPU utilization when active; inactive = 0.
  Network port power: 2 W per active link. These are **contractual modeling
  assumptions**, not physical measurements of this laptop or the routers.
* Pod fallback: 100 W/core × measured CPU usage. No double counting of
  idle power or addition of pod power to total node power.
* Dashboard energy is a 15 s rectangular integration approximation on
  the selected range with a coverage requirement. Final scenario analysis
  must integrate the actual run samples and disclose missing observations.
* Fixed illustrative location-based factor: 577 gCO2e/kWh, Morocco 2025
  electricity generation intensity, Ember Yearly Electricity Data (CC BY 4.0),
  rounded as published at https://interva.co/country/morocco/ember-carbon-intensity
  and https://worldpowermonitor.com/countries/morocco/history/.
  Source data: https://ember-energy.org/data/yearly-electricity-data/.
  This is generation intensity, not a direct measure of emissions on site.

## E3 — physical metering

```bash
systemd-detect-virt || true
ls -l /sys/class/powercap
python3 monitoring/kepler/probe_rapl.py
```

If permissions are the problem, repeat the read-only probe with sudo.
Kepler 0.11.2 is pinned in `monitoring/kepler/install.sh` for the isolated
experiment. Do not sum Kepler node package power over k3d containers:
the four containers may see the same physical laptop counters. Until a
real physical measurement path is verified, `green_host_rapl_watts`
is absent, and the documented model is used for pod power.

Prometheus, Grafana, Alertmanager and non-DaemonSet support services
must reside on protected nodes. The node exporter is a DaemonSet, but its
host CPU metrics are not used for the k3d CPU calculation.

## Integration still required

R3 real exporter on host bridge port 9108 (metrics only), optimizer metrics
on 8000, RAPL exporter on 9109 if the real probe succeeds, experimental
load/CSV/A-B-C automation and full integrated stop/restart validation.

Only if a real RAPL probe succeeds, start the host exporter in a separate
terminal, using the Docker network gateway (sudo only if the counter permissions
require it):

```bash
GATEWAY="$(docker network inspect k3d-green -f '{{(index .IPAM.Config 0).Gateway}}')"
python3 monitoring/kepler/rapl_exporter.py --bind "$GATEWAY"
```

The physical series disappears on read errors, and is never synthesized.
Stop this process with Ctrl+C when finished.
