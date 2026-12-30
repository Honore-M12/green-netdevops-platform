"""Read-only inspection of k3d Docker containers."""

import json
import subprocess
from dataclasses import dataclass

from optimizer.detectors import KNOWN_NODES
from optimizer.models import ExternalServiceError


@dataclass(frozen=True, slots=True)
class ContainerState:
    name: str
    running: bool


class DockerStateClient:
    def __init__(self, timeout: float = 5):
        self.timeout = timeout

    def inspect_nodes(self) -> dict[str, ContainerState]:
        try:
            result = subprocess.run(
                [
                    "docker",
                    "inspect",
                    "--type",
                    "container",
                    *sorted(KNOWN_NODES),
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=True,
            )

            payload = json.loads(result.stdout)
            states = {}

            for item in payload:
                name = item["Name"].removeprefix("/")
                running = item["State"]["Running"]

                if name in states or type(running) is not bool:
                    raise ValueError("Invalid container inventory")

                states[name] = ContainerState(name, running)

            if set(states) != KNOWN_NODES:
                raise ValueError("Incomplete container inventory")

            return states

        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            raise ExternalServiceError(f"Docker inspection failed: {exc}") from exc
