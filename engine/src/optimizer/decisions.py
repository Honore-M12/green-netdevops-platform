"""Optimization decision candidates."""

from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    NONE = "none"
    CONSOLIDATE = "consolidate_node"
    RESTORE = "restore_node"
    RIGHTSIZE = "rightsize_pod"


@dataclass(frozen=True, slots=True)
class Decision:
    action: Action
    target: str | None
    reason: str

    @property
    def actionable(self) -> bool:
        return self.action != Action.NONE
