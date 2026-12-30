"""Ansible command implementation; no untrusted container/interface names."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from backend import DockerBackend, LINKS, link_payload  # noqa: E402


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("disable", "enable", "verify", "reset"))
    cli.add_argument("link_id", choices=(*LINKS, "ALL"))
    args = cli.parse_args()
    backend = DockerBackend()
    if args.action == "reset":
        if args.link_id != "ALL":
            cli.error("Reset operates on ALL")
        changed = backend.reset()
        print(json.dumps({"changed": changed, "verified": True}))
    elif args.action == "verify":
        states = backend.inventory() if args.link_id == "ALL" else {args.link_id: backend.observe(args.link_id)}
        print(json.dumps({"changed": False, "links": [link_payload(key, state) for key, state in states.items()]}))
    else:
        if args.link_id not in LINKS:
            cli.error("Select one link")
        changed = backend.change(args.link_id, "down" if args.action == "disable" else "up")
        print(json.dumps({"changed": changed, "verified": True}))


if __name__ == "__main__":
    main()
