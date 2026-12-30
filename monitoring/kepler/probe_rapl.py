"""E3: verify two real top-level Intel RAPL package counter readings."""

import pathlib
import time

ROOT = pathlib.Path("/sys/class/powercap")


def packages():
    result = {}
    for zone in sorted(ROOT.glob("intel-rapl:*")):
        if zone.name.count(":") != 1:
            continue  # Do not count subdomains twice.
        name = (zone / "name").read_text().strip()
        if not name.startswith("package-"):
            continue
        energy = int((zone / "energy_uj").read_text())
        maximum = int((zone / "max_energy_range_uj").read_text())
        if not 0 <= energy < maximum:
            raise ValueError(f"Invalid counter: {zone}")
        result[zone.name] = (name, energy, maximum)
    if not result:
        raise ValueError("No Intel RAPL package counters found")
    return result


def delta(before, after, seconds):
    if set(before) != set(after) or seconds <= 0:
        raise ValueError("RAPL package inventory changed")
    watts = 0.0
    for zone, (name, old, maximum) in before.items():
        new_name, new, new_max = after[zone]
        if name != new_name or maximum != new_max:
            raise ValueError("RAPL counter identity changed")
        watts += ((new - old) % maximum) / 1e6 / seconds
    return watts


def main():
    try:
        started = time.monotonic()
        first = packages()
        time.sleep(3)
        second = packages()
        elapsed = time.monotonic() - started
        power = delta(first, second, elapsed)
        print(f"First energy_uj: {first}")
        print(f"Second energy_uj: {second}")
        print(f"Elapsed: {elapsed:.3f} s; measured package power: {power:.3f} W")
        if power <= 0:
            raise ValueError("Counters did not advance")
    except (OSError, ValueError) as exc:
        raise SystemExit(f"E3 RAPL unavailable under current permissions: {exc}") from exc


if __name__ == "__main__":
    main()
