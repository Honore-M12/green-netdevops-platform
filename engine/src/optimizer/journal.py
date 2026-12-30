"""Persistent JSONL decision journal."""

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from optimizer.decisions import Action


class JournalError(RuntimeError):
    """The decision journal cannot be trusted."""


VALID_RESULTS = frozenset({"success", "failed", "skipped"})

NODE_ACTIONS = frozenset(
    {
        Action.CONSOLIDATE.value,
        Action.RESTORE.value,
    }
)


@dataclass(frozen=True, slots=True)
class JournalEntry:
    timestamp: str
    run_id: str
    rule: str
    target: str | None
    observed: dict
    action: str
    dry_run: bool
    result: str
    detail: str

    @property
    def epoch(self) -> float:
        return datetime.fromisoformat(self.timestamp).timestamp()


def validate_entry(entry: JournalEntry) -> None:
    timestamp = datetime.fromisoformat(entry.timestamp)

    if timestamp.utcoffset() != UTC.utcoffset(None):
        raise ValueError("Timestamp must be UTC")

    if entry.result not in VALID_RESULTS:
        raise ValueError("Invalid action result")

    if entry.action not in {a.value for a in Action}:
        raise ValueError("Invalid action")

    if type(entry.dry_run) is not bool:
        raise ValueError("Invalid dry-run flag")

    if not isinstance(entry.observed, dict):
        raise ValueError("Invalid observations")

    for value in (
        entry.run_id,
        entry.rule,
        entry.detail,
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid journal text field")

    if entry.target is not None and (not isinstance(entry.target, str) or not entry.target.strip()):
        raise ValueError("Invalid action target")

    if entry.action != Action.NONE.value and not entry.target:
        raise ValueError("Missing action target")

    if entry.action == Action.NONE.value and entry.result != "skipped":
        raise ValueError("Invalid no-action result")

    json.dumps(asdict(entry), allow_nan=False)


def make_entry(
    *,
    run_id: str,
    action: Action,
    target: str | None,
    observed: dict,
    dry_run: bool,
    result: str,
    detail: str,
    timestamp: float | None = None,
) -> JournalEntry:
    date = datetime.now(UTC) if timestamp is None else datetime.fromtimestamp(timestamp, UTC)

    entry = JournalEntry(
        timestamp=date.isoformat(),
        run_id=run_id,
        rule=action.value,
        target=target,
        observed=observed,
        action=action.value,
        dry_run=dry_run,
        result=result,
        detail=detail,
    )

    validate_entry(entry)

    return entry


class DecisionJournal:
    def __init__(self, path: Path):
        self.path = Path(path)

    def initialize(self) -> None:
        """Explicitly initialize a new journal without overwriting."""

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)

            with self.path.open("x", encoding="utf-8") as stream:
                stream.flush()
                os.fsync(stream.fileno())

            fd = os.open(
                self.path.parent,
                os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                os.fsync(fd)
            finally:
                os.close(fd)

        except OSError as exc:
            raise JournalError(f"Journal initialization failed: {exc}") from exc

    def read(self) -> list[JournalEntry]:
        entries = []

        try:
            with self.path.open("r", encoding="utf-8") as stream:
                for number, line in enumerate(stream, 1):
                    if not line.endswith("\n"):
                        raise ValueError(f"Incomplete journal line {number}")

                    entry = JournalEntry(**json.loads(line))

                    validate_entry(entry)
                    entries.append(entry)

            return entries

        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            OverflowError,
        ) as exc:
            raise JournalError(f"Journal cannot be read: {exc}") from exc

    def append(self, entry: JournalEntry) -> None:
        try:
            validate_entry(entry)

            # Do not silently create or replace a missing journal.
            fd = os.open(
                self.path,
                os.O_WRONLY | os.O_APPEND,
            )

            with os.fdopen(fd, "a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps(
                        asdict(entry),
                        allow_nan=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )

                stream.flush()
                os.fsync(stream.fileno())

        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:
            raise JournalError(f"Journal append failed: {exc}") from exc

    def last_node_action(self) -> float | None:
        return max(
            (
                entry.epoch
                for entry in self.read()
                if not entry.dry_run
                and entry.action in NODE_ACTIONS
                and entry.result in {"success", "failed"}
            ),
            default=None,
        )

    def last_rightsize(self, target: str) -> float | None:
        return max(
            (
                entry.epoch
                for entry in self.read()
                if not entry.dry_run
                and entry.action == Action.RIGHTSIZE.value
                and entry.target == target
                and entry.result in {"success", "failed"}
            ),
            default=None,
        )
