import csv
import subprocess
import time
from pathlib import Path

import httpx

BASE_URL = "http://127.0.0.1:8080"

RESULTS = Path.home() / "r3-results"
RESULTS.mkdir(exist_ok=True)

LINKS = {
    "LINK-S0": ("clab-green-r1", "eth1"),
    "LINK-A0": ("clab-green-r1", "eth2"),
    "LINK-A1": ("clab-green-r2", "eth1"),
    "LINK-A2": ("clab-green-r3", "eth1"),
}

records = []

client = httpx.Client(
    base_url=BASE_URL,
    timeout=15,
    trust_env=False,
)


def request(method, path, expected=200):
    start = time.monotonic()

    response = client.request(method, path)

    elapsed = time.monotonic() - start

    passed = (
        response.status_code == expected
        and elapsed < 5
    )

    result = "PASS" if passed else "FAIL"

    records.append([
        method,
        path,
        response.status_code,
        expected,
        round(elapsed, 4),
        result,
    ])

    print(
        f"[{result}] {method} {path} "
        f"HTTP={response.status_code} "
        f"time={elapsed:.3f}s"
    )

    assert response.status_code == expected, response.text
    assert elapsed < 5, "Response time exceeded limit"

    data = response.json()

    if expected >= 400:
        assert isinstance(data.get("error"), str)
        assert data["error"]

    return data


def real_status(link_id):
    container, interface = LINKS[link_id]

    result = subprocess.run(
        [
            "sudo", "-n", "docker", "exec",
            container, "cat",
            f"/sys/class/net/{interface}/operstate",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )

    return result.stdout.strip()


def verify(link_id, expected):
    actual = real_status(link_id)

    assert actual == expected, (
        f"{link_id}: expected {expected}, got {actual}"
    )

    print(f"[PASS] Real interface {link_id} = {actual}")


def save_results():
    output = RESULTS / "api-contract.csv"

    with output.open("w", newline="") as file:
        writer = csv.writer(file)

        writer.writerow([
            "method",
            "endpoint",
            "http_code",
            "expected_code",
            "duration_seconds",
            "http_and_time_result",
        ])

        writer.writerows(records)

    print(f"Results saved in {output}")


def restore():
    print("\n=== SAFETY RESTORATION ===")
    errors = []

    for link_id in ("LINK-A1", "LINK-A2"):
        try:
            if real_status(link_id) != "up":
                response = client.post(
                    f"/links/{link_id}/enable"
                )
                response.raise_for_status()

            verify(link_id, "up")

        except Exception as exc:
            print(f"[WARNING] {link_id}: {exc}")
            errors.append(link_id)

    if errors:
        raise RuntimeError(f"Restoration failed: {errors}")


def main():
    print("======================================")
    print(" GREEN NETDEVOPS - API CONTRACT TEST")
    print("======================================")

    print("\n=== HEALTH ===")

    health = request("GET", "/health")
    assert health == {"status": "ok"}

    print("\n=== LIST LINKS ===")

    data = request("GET", "/links")
    links = data["links"]

    assert len(links) == 4
    assert {x["link_id"] for x in links} == set(LINKS)

    print("[PASS] Four expected links detected")

    print("\n=== INDIVIDUAL LINKS ===")

    for link_id in LINKS:
        data = request("GET", f"/links/{link_id}")

        required = {
            "link_id",
            "node",
            "router",
            "interface",
            "status",
        }

        assert required.issubset(data)
        assert data["link_id"] == link_id
        assert data["status"] == "up"

        verify(link_id, "up")

    print("\n=== UNKNOWN LINK ===")

    request("GET", "/links/LINK-UNKNOWN", 404)
    request("POST", "/links/LINK-UNKNOWN/disable", 404)
    request("POST", "/links/LINK-UNKNOWN/enable", 404)

    print("\n=== PROTECTED LINKS ===")

    for link_id in ("LINK-S0", "LINK-A0"):
        request("POST", f"/links/{link_id}/disable", 403)
        verify(link_id, "up")

    print("\n=== IDEMPOTENCE ===")

    for link_id in ("LINK-A1", "LINK-A2"):

        for action, expected in [
            ("disable", "down"),
            ("disable", "down"),
            ("enable", "up"),
            ("enable", "up"),
        ]:
            data = request(
                "POST",
                f"/links/{link_id}/{action}",
            )

            assert data["link_id"] == link_id
            assert data["status"] == expected

            verify(link_id, expected)

    print("\n=== GLOBAL RESET ===")

    for link_id in ("LINK-A1", "LINK-A2"):
        data = request(
            "POST",
            f"/links/{link_id}/disable",
        )

        assert data["status"] == "down"
        verify(link_id, "down")

    for link_id in ("LINK-S0", "LINK-A0"):
        verify(link_id, "up")

    for iteration in range(2):
        data = request("POST", "/links/reset")

        assert data == {
            "reset": True,
            "links": 4,
        }

        for link_id in LINKS:
            verify(link_id, "up")

    print("\n=== FINAL VERIFICATION ===")

    data = request("GET", "/links")

    assert len(data["links"]) == 4
    assert all(
        item["status"] == "up"
        for item in data["links"]
    )

    print("\n======================================")
    print(f"HTTP requests passed: {len(records)}")
    print(f"Maximum latency: {max(r[4] for r in records):.3f}s")
    print(f"Average latency: {sum(r[4] for r in records)/len(records):.3f}s")
    print("======================================")


if __name__ == "__main__":
    try:
        main()
    finally:
        save_results()
        try:
            restore()
        finally:
            client.close()

    print("ALL API CONTRACT TESTS PASSED")
