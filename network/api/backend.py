"""Read and modify real containerlab router interfaces, with fixed allow-lists."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass


@dataclass(frozen=True)
class Link:
    link_id: str
    node: str
    router: str
    interface: str
    address: str
    network: str
    protected: bool = False


LINKS = {
    link.link_id: link
    for link in (
        Link("LINK-S0", "k3d-green-server-0", "r1", "eth1", "10.50.1.2", "10.50.1.0/30", True),
        Link("LINK-A0", "k3d-green-agent-0", "r1", "eth2", "10.50.2.2", "10.50.2.0/30", True),
        Link("LINK-A1", "k3d-green-agent-1", "r2", "eth1", "10.50.3.2", "10.50.3.0/30"),
        Link("LINK-A2", "k3d-green-agent-2", "r3", "eth1", "10.50.4.2", "10.50.4.0/30"),
    )
}
ROUTERS = ("r1", "r2", "r3")
PREFIX = "clab-green-net-"


class NetworkFailure(RuntimeError):
    pass


def checked_run(args, timeout=1.2):
    try:
        return subprocess.run(args, text=True, capture_output=True, check=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise NetworkFailure(f"Command failed: {args[0]} {args[1]}: {exc}") from exc


def router_exec(router, *args):
    if router not in ROUTERS:
        raise NetworkFailure("Unknown router")
    return checked_run(["docker", "exec", PREFIX + router, *args])


@dataclass(frozen=True)
class InterfaceState:
    status: str
    ifindex: int
    received: int
    sent: int


def parse_interface(row):
    flags = set(row["flags"])
    # A veth is operational only when both administrative and carrier flags are present.
    status = "up" if {"UP", "LOWER_UP"}.issubset(flags) else "down"
    stats = row.get("stats64") or row.get("stats")
    received, sent = int(stats["rx"]["bytes"]), int(stats["tx"]["bytes"])
    if received < 0 or sent < 0:
        raise NetworkFailure("Negative counter")
    return InterfaceState(status, int(row["ifindex"]), received, sent)


class DockerBackend:
    @staticmethod
    def observe_router(router):
        try:
            rows = json.loads(router_exec(router, "ip", "-j", "-s", "link", "show"))
            return {
                link.link_id: parse_interface(next(row for row in rows if row["ifname"] == link.interface))
                for link in LINKS.values()
                if link.router == router
            }
        except (KeyError, TypeError, ValueError, StopIteration) as exc:
            raise NetworkFailure(f"Missing or invalid link state on {router}") from exc

    def inventory(self):
        # Independent routers are read concurrently; no synthetic samples on errors.
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.observe_router, ROUTERS))
        observed = {key: val for group in results for key, val in group.items()}
        if set(observed) != set(LINKS):
            raise NetworkFailure("Incomplete network topology")
        return observed

    def observe(self, link_id):
        link = LINKS[link_id]
        return self.observe_router(link.router)[link_id]

    def change(self, link_id, wanted):
        link = LINKS[link_id]
        if wanted not in {"up", "down"}:
            raise NetworkFailure("Invalid target state")
        if wanted == "down" and link.protected:
            raise NetworkFailure("Protected link cannot be disabled")
        if self.observe(link_id).status == wanted:
            return False
        method = os.getenv("NETWORK_LINK_CONTROL", "ip")
        if method == "ip":
            router_exec(link.router, "ip", "link", "set", "dev", link.interface, wanted)
        elif method == "vtysh":
            command = "shutdown" if wanted == "down" else "no shutdown"
            router_exec(link.router, "vtysh", "-c", "configure terminal",
                        "-c", f"interface {link.interface}", "-c", command)
        else:
            raise NetworkFailure("Unknown interface control method")
        if self.observe(link_id).status != wanted:
            raise NetworkFailure(f"Link verification failed: {link_id}")
        return True

    def reset(self):
        changed = False
        for link_id in LINKS:
            changed = self.change(link_id, "up") or changed
        if any(state.status != "up" for state in self.inventory().values()):
            raise NetworkFailure("Reset incomplete")
        return changed


def link_payload(link_id, state):
    link = LINKS[link_id]
    return {"link_id": link_id, "node": link.node, "router": link.router,
            "interface": link.interface, "status": state.status}
