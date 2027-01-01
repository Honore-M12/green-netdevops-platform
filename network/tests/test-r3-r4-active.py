import subprocess
import time

from optimizer.actions.network import NetworkClient
from optimizer.models import ExternalServiceError

client = NetworkClient(
    base_url="http://127.0.0.1:8080",
    timeout=5,
    dry_run=False,
)

LINK = "LINK-A2"


def real_status():
    result = subprocess.run(
        [
            "sudo", "-n", "docker", "exec",
            "clab-green-r3",
            "cat",
            "/sys/class/net/eth1/operstate",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )

    return result.stdout.strip()


def verify_link(expected):
    link = client.get_link(LINK)
    actual = real_status()

    print(f"R4 reported status : {link.status}")
    print(f"Linux real status  : {actual}")

    assert link.status == expected
    assert actual == expected

    print("[PASS] Interface state confirmed")


def show_links():
    links = client.list_links()

    for link in links:
        print(f"{link.link_id}: {link.status}")

    return {link.link_id: link.status for link in links}


def action(name, function, expected):
    start = time.monotonic()

    result = function(LINK)

    elapsed = time.monotonic() - start

    print(f"Action   : {name}")
    print(f"Result   : {result}")
    print(f"Duration : {elapsed:.3f}s")

    assert result == expected
    assert elapsed < 5

    print("[PASS] Action completed within 5 seconds")


def restore():
    print("\n=== SAFETY RESTORATION ===")

    try:
        if real_status() != "up":
            client.enable(LINK)

        if real_status() != "up":
            raise RuntimeError("Restoration failed")

    except Exception as exc:
        print(f"[WARNING] {exc}")

        subprocess.run(
            [
                "sudo", "-n", "docker", "exec",
                "clab-green-r3",
                "ip", "link", "set",
                "dev", "eth1", "up",
            ],
            check=True,
            timeout=5,
        )

        time.sleep(1)

        if real_status() != "up":
            raise RuntimeError("Emergency restoration failed")

    print("[PASS] LINK-A2 restored")


def main():
    print("========================================")
    print(" GREEN NETDEVOPS - ACTIVE INTEGRATION")
    print(" R4 OPTIMIZER CLIENT / R3 NETWORK API")
    print("========================================")

    print("\n=== TEST 1 - INITIAL STATE ===")

    assert client.health()

    states = show_links()

    assert len(states) == 4
    assert all(value == "up" for value in states.values())

    verify_link("up")

    active = subprocess.check_output(
        [
            "sudo", "-n", "docker", "ps",
            "-q", "--filter", "name=green-iperf",
        ],
        text=True,
    ).strip()

    if active:
        raise RuntimeError("Active traffic detected")

    try:
        print("\n=== TEST 2 - DISABLE FROM R4 ===")

        action("DISABLE", client.disable, "down")

        verify_link("down")

        print("\n=== TEST 3 - OTHER LINKS ===")

        states = show_links()

        assert states["LINK-S0"] == "up"
        assert states["LINK-A0"] == "up"
        assert states["LINK-A1"] == "up"
        assert states["LINK-A2"] == "down"

        print("[PASS] Other links remain UP")

        print("\n=== TEST 4 - DISABLE IDEMPOTENCE ===")

        action("DISABLE AGAIN", client.disable, "down")

        verify_link("down")

        print("\n=== TEST 5 - ENABLE FROM R4 ===")

        action("ENABLE", client.enable, "up")

        verify_link("up")

        print("\n=== TEST 6 - ENABLE IDEMPOTENCE ===")

        action("ENABLE AGAIN", client.enable, "up")

        verify_link("up")

        print("\n=== TEST 7 - PROTECTED LINKS ===")

        for link_id in ("LINK-S0", "LINK-A0"):
            try:
                client.disable(link_id)

            except ExternalServiceError as exc:
                assert "Protected link" in str(exc)
                print(f"[PASS] {link_id} protected")

            else:
                raise AssertionError("Protection failure")

        print("\n=== TEST 8 - FINAL STATE ===")

        states = show_links()

        assert all(value == "up" for value in states.values())

        print("[PASS] All four links operational")

    finally:
        restore()

    print("\n========================================")
    print(" R3 / R4 ACTIVE INTEGRATION PASSED")
    print("========================================")


if __name__ == "__main__":
    try:
        main()
    finally:
        client.session.close()
