import time

from optimizer.actions.network import NetworkClient
from optimizer.models import ExternalServiceError

client = NetworkClient(
    base_url="http://127.0.0.1:8080",
    timeout=5,
    dry_run=True,
)

print("==========================================")
print(" GREEN NETDEVOPS - R3 / R4 INTEGRATION")
print("==========================================")

print("\n=== TEST 1 - API HEALTH ===")

start = time.monotonic()

assert client.health() is True

elapsed = time.monotonic() - start

print("[PASS] R4 connected to R3")
print(f"Response time: {elapsed:.3f}s")

print("\n=== TEST 2 - NETWORK DISCOVERY ===")

start = time.monotonic()

links = client.list_links()

elapsed = time.monotonic() - start

assert len(links) == 4
assert elapsed < 5

print("[PASS] Four network links discovered")
print(f"Response time: {elapsed:.3f}s")

print("\n=== TEST 3 - TOPOLOGY VALIDATION ===")

for link in links:
    print("--------------------------------")
    print(f"Link      : {link.link_id}")
    print(f"Node      : {link.node}")
    print(f"Router    : {link.router}")
    print(f"Interface : {link.interface}")
    print(f"Status    : {link.status}")

    assert link.status == "up"

print("[PASS] Compatible network topology")

print("\n=== TEST 4 - INDIVIDUAL LINKS ===")

for link_id in [
    "LINK-S0",
    "LINK-A0",
    "LINK-A1",
    "LINK-A2",
]:
    start = time.monotonic()

    link = client.get_link(link_id)

    elapsed = time.monotonic() - start

    assert link.link_id == link_id
    assert link.status == "up"
    assert elapsed < 5

    print(f"[PASS] {link_id} - {elapsed:.3f}s")

print("\n=== TEST 5 - UNKNOWN LINK ===")

try:
    client.get_link("LINK-UNKNOWN")
except ExternalServiceError as exc:
    assert "Unknown link" in str(exc)
    print("[PASS] Unknown identifier rejected")
else:
    raise AssertionError("Unknown link accepted")

print("\n=== TEST 6 - PROTECTED LINKS ===")

for link_id in ["LINK-S0", "LINK-A0"]:
    try:
        client.disable(link_id)
    except ExternalServiceError as exc:
        assert "Protected link" in str(exc)
        print(f"[PASS] {link_id} protected by R4")
    else:
        raise AssertionError("Protection failure")

print("\n=== TEST 7 - DRY RUN SAFETY ===")

try:
    client.disable("LINK-A2")
except ExternalServiceError as exc:
    assert "dry-run" in str(exc)
    print("[PASS] Mutation blocked in dry-run")
else:
    raise AssertionError("Dry-run protection failure")

print("\n=== TEST 8 - FINAL VERIFICATION ===")

links = client.list_links()

assert len(links) == 4
assert all(link.status == "up" for link in links)

print("[PASS] All interfaces remain UP")

client.session.close()

print("\n==========================================")
print(" R3 / R4 READ-ONLY INTEGRATION PASSED")
print("==========================================")
