import json
import os
import subprocess
from pathlib import Path

import yaml


BASE_DIR = Path(__file__).resolve().parent
PLAYBOOK_DIR = BASE_DIR.parent / "playbooks"
LINKS_FILE = PLAYBOOK_DIR / "vars" / "links.yml"

with LINKS_FILE.open(encoding="utf-8") as file:
    NETWORK_LINKS = yaml.safe_load(file)["network_links"]

# Three-router full mesh laboratory
ACTIVE_LINKS = ("LINK-S0", "LINK-A0", "LINK-A1", "LINK-A2")


def get_link_status(link_id: str) -> dict:
    if link_id not in NETWORK_LINKS:
        raise KeyError(link_id)

    if link_id not in ACTIVE_LINKS:
        raise RuntimeError("Link not deployed in current topology")

    env = os.environ.copy()
    env["ANSIBLE_STDOUT_CALLBACK"] = "ansible.posix.json"
    env["ANSIBLE_NOCOLOR"] = "1"

    command = [
        "/usr/bin/ansible-playbook",
        "-i",
        "localhost,",
        str(PLAYBOOK_DIR / "verify.yml"),
        "-e",
        json.dumps({"link_id": link_id}),
    ]

    try:
        result = subprocess.run(
            command,
            cwd=PLAYBOOK_DIR,
            capture_output=True,
            text=True,
            env=env,
            timeout=4,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Ansible execution timeout") from exc
    except (subprocess.CalledProcessError, OSError) as exc:
        raise RuntimeError("Ansible execution failed") from exc

    try:
        data = json.loads(result.stdout)

        for play in data["plays"]:
            for task in play["tasks"]:
                host = task.get("hosts", {}).get("localhost", {})
                message = host.get("msg")

                if not isinstance(message, dict):
                    continue

                if message.get("link_id") != link_id:
                    continue

                if message.get("status") not in ("up", "down"):
                    continue

                return {
                    "link_id": message["link_id"],
                    "node": message["node"],
                    "router": message["router"],
                    "interface": message["interface"],
                    "status": message["status"],
                }

    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Invalid Ansible response") from exc

    raise RuntimeError("Interface status unavailable")


def manage_link(link_id: str, action: str) -> dict:
    if link_id not in NETWORK_LINKS:
        raise KeyError(link_id)

    if link_id not in ACTIVE_LINKS:
        raise RuntimeError("Link not deployed in current topology")

    if action not in ("enable", "disable"):
        raise ValueError("Invalid action")

    link = NETWORK_LINKS[link_id]

    if action == "disable" and link["protected"]:
        raise PermissionError("Protected link cannot be disabled")

    expected_state = "up" if action == "enable" else "down"

    env = os.environ.copy()
    env["ANSIBLE_STDOUT_CALLBACK"] = "ansible.posix.json"
    env["ANSIBLE_NOCOLOR"] = "1"

    command = [
        "/usr/bin/ansible-playbook",
        "-i",
        "localhost,",
        str(PLAYBOOK_DIR / f"{action}.yml"),
        "-e",
        json.dumps({"link_id": link_id}),
    ]

    try:
        result = subprocess.run(
            command,
            cwd=PLAYBOOK_DIR,
            capture_output=True,
            text=True,
            env=env,
            timeout=4,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Ansible execution timeout") from exc
    except (subprocess.CalledProcessError, OSError) as exc:
        raise RuntimeError("Ansible execution failed") from exc

    try:
        data = json.loads(result.stdout)

        for play in data["plays"]:
            for task in play["tasks"]:
                host = task.get("hosts", {}).get("localhost", {})
                message = host.get("msg")

                if not isinstance(message, dict):
                    continue

                if message.get("link_id") != link_id:
                    continue

                if message.get("status") == expected_state:
                    return {
                        "link_id": link_id,
                        "status": message["status"],
                    }

    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Invalid Ansible response") from exc

    raise RuntimeError("Interface state verification failed")
